"""Week 10: fast 6T SRAM evaluator under Vt mismatch (lookup-table devices, batched, numpy only).

Device currents come from SKY130 ngspice Id(Vgs, Vds) tables (w10_tables.py), so the nominal
behaviour matches SPICE closely while one VTC costs microseconds. Everything is vectorised over
Monte Carlo samples: arrays have shape (S, N) = (samples, input-voltage points).

Cell (left half drives Q, right half drives QB):

        VDD          VDD
         |            |
       PU_L          PU_R           mismatch vector z in R^6 (standard normal):
  BL -PG_L- Q ----- QB -PG_R- BLB      z = (pd_L, pg_L, pu_L, pd_R, pg_R, pu_R)
       PD_L          PD_R           dVt_i = sigma_i z_i,  sigma_i = A_vt / sqrt(W_i L)   (Pelgrom)
         |            |
        GND          GND

Metrics
  read SNM   Seevinck butterfly of the two halves with WL = VDD - wl_ud and BL = BLB = VDD.
  write margin  WM = VM_R - V_Q,write : V_Q,write is the left node with QB = 0, WL = VDD and
             BL = -nbl (pull-up fights pass gate); VM_R is the trip point of the right half. WM > 0
             means the right inverter flips, i.e. the write succeeds (static write-trip criterion).
  read current, hold leakage, cell area (layout-inspired toy model) -- nominal, no mismatch.
Assist knobs: wl_ud (word-line under-drive during read) and nbl (negative bit-line during write).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
L_UM = 0.15
VDD = 0.9                                # low-voltage operating point (SKY130 nominal is 1.8 V)
A_VT_N, A_VT_P = 5.0e-3, 5.0e-3          # Pelgrom coefficients [V um] (assumption: ~1 mV um per nm tox)
S_MIN = 0.10                             # read fails if SNM < 100 mV (noise allowance, ~0.1 VDD)
NV = 41                                  # VTC points

# --8<-- [start:space]
SPACE = {                                # name: (low, high, unit)
    "w_pd": (0.42, 1.26, "um"),
    "w_pg": (0.42, 0.84, "um"),
    "w_pu": (0.42, 0.84, "um"),
    "wl_ud": (0.0, 0.2, "V"),            # read assist: WL under-drive
    "nbl": (0.0, 0.2, "V"),              # write assist: negative bit line
}
NAMES = list(SPACE)
SPEC = {"beta_read_min": 6.0, "beta_write_min": 6.0, "i_read_min_uA": 8.0, "leak_max_pA": 10.0}
# --8<-- [end:space]


# ------------------------------------------------------------------ device tables
class Tables:
    def __init__(self, path: Path | None = None):
        p = Path(path) if path else self.default_path()
        t = np.load(p)
        self.vgs, self.vds = t["vgs"].astype(float), t["vds"].astype(float)
        self.log = {"n": t["log_i_n"].astype(float), "p": t["log_i_p"].astype(float)}
        self.w = {"n": t["w_n"].astype(float), "p": t["w_p"].astype(float)}
        self.dg, self.dd = self.vgs[1] - self.vgs[0], self.vds[1] - self.vds[0]
        self.source = str(p)

    @staticmethod
    def default_path() -> Path:
        run = REPO / "runs" / "week10" / "sky130_iv_tables.npz"
        return run if run.exists() else HERE / "data" / "sky130_iv_tables.npz"

    def _table(self, typ: str, w: float) -> np.ndarray:
        ws, tabs = self.w[typ], self.log[typ]
        if w <= ws[0]:
            return tabs[0]
        if w >= ws[-1]:
            return tabs[-1]
        k = int(np.searchsorted(ws, w)) - 1
        f = (w - ws[k]) / (ws[k + 1] - ws[k])
        return (1 - f) * tabs[k] + f * tabs[k + 1]

    def ids(self, typ: str, w: float, vgs, vds):
        """|Id| [A] for vds >= 0 (bilinear in log10 current; linear in vds below the first grid step)."""
        tab = self._table(typ, w)
        vgs = np.clip(vgs, self.vgs[0], self.vgs[-1] - 1e-9)
        vds_c = np.clip(vds, self.dd, self.vds[-1] - 1e-9)
        x = (vgs - self.vgs[0]) / self.dg
        y = (vds_c - self.vds[0]) / self.dd
        i0, j0 = np.floor(x).astype(int), np.floor(y).astype(int)
        fx, fy = x - i0, y - j0
        l = (tab[i0, j0] * (1 - fx) * (1 - fy) + tab[i0 + 1, j0] * fx * (1 - fy) +
             tab[i0, j0 + 1] * (1 - fx) * fy + tab[i0 + 1, j0 + 1] * fx * fy)
        cur = 10.0 ** l * w
        return np.where(vds < self.dd, cur * np.maximum(vds, 0.0) / self.dd, cur)

    def nfet(self, w, vg, vd, vs):
        """Current flowing drain -> source (negative if reversed); terminals swap automatically."""
        fwd = vd >= vs
        lo = np.where(fwd, vs, vd)
        i = self.ids("n", w, vg - lo, np.abs(vd - vs))
        return np.where(fwd, i, -i)

    def pfet(self, w, vg, vd, vs):
        """Current flowing source -> drain for a p-FET (source = higher terminal)."""
        fwd = vs >= vd
        hi = np.where(fwd, vs, vd)
        i = self.ids("p", w, hi - vg, np.abs(vs - vd))
        return np.where(fwd, i, -i)


_TAB: Tables | None = None


def tables() -> Tables:
    global _TAB
    if _TAB is None:
        _TAB = Tables()
    return _TAB


# ------------------------------------------------------------------ circuit solves
# --8<-- [start:half]
def half_vtc(d: dict, vin, wl, bl, dvt, vdd=VDD, iters=26):
    """Node voltage q of one half-cell for input vin (KCL by bisection; vectorised).

    d: sizes {w_pd, w_pg, w_pu}; dvt: (pd, pg, pu) arrays broadcastable to vin.
    KCL at q:  I_pu(into q) + I_pg(BL -> q) - I_pd(q -> gnd) = 0, monotonically decreasing in q.
    """
    t = tables()
    dpd, dpg, dpu = dvt
    lo = np.full(np.broadcast(vin, dpd).shape, min(bl, 0.0) - 0.05)
    hi = np.full_like(lo, vdd + 0.05)
    for _ in range(iters):
        q = 0.5 * (lo + hi)
        f = (t.pfet(d["w_pu"], vin + dpu, q, vdd) + t.nfet(d["w_pg"], wl - dpg, bl, q)
             - t.nfet(d["w_pd"], vin - dpd, q, 0.0))
        lo = np.where(f > 0, q, lo)
        hi = np.where(f > 0, hi, q)
    return 0.5 * (lo + hi)
# --8<-- [end:half]


def _interp_rows(xq, xp, fp):
    """Row-wise linear interpolation: xp rows strictly increasing. Shapes (S,G), (S,N), (S,N)."""
    S, N = xp.shape
    off = (np.arange(S) * 1e3)[:, None]
    flat = (xp + off).ravel()
    idx = np.searchsorted(flat, (xq + off).ravel()).reshape(xq.shape) - (np.arange(S) * N)[:, None]
    idx = np.clip(idx, 1, N - 1)
    x0 = np.take_along_axis(xp, idx - 1, 1)
    x1 = np.take_along_axis(xp, idx, 1)
    y0 = np.take_along_axis(fp, idx - 1, 1)
    y1 = np.take_along_axis(fp, idx, 1)
    return y0 + (y1 - y0) * (xq - x0) / np.where(x1 > x0, x1 - x0, 1.0)


# --8<-- [start:snm]
def snm_batch(v, fa, fb, G=161, lobe: int | None = None):
    """Seevinck SNM for S butterflies at once. v: (N,), fa/fb: (S,N) VTCs of the two halves.

    Same construction as labs/week03/spice.snm_butterfly (rotate by 45 deg, largest vertical gap in
    each lobe / sqrt 2, take the smaller lobe), vectorised over rows. lobe=1 or 2 returns that lobe
    only (smooth in the mismatch, which the MPFP search needs; the min() of the two is not)."""
    s2 = np.sqrt(2.0)
    V = np.broadcast_to(v, fa.shape)
    ua, wa = (V - fa) / s2, (V + fa) / s2           # increasing in v
    ub, wb = (fb - V) / s2, (fb + V) / s2           # decreasing in v -> flip
    ub, wb = ub[:, ::-1], wb[:, ::-1]
    ua = ua + 1e-9 * np.arange(ua.shape[1])         # strictly increasing for searchsorted
    ub = ub + 1e-9 * np.arange(ub.shape[1])
    lo = np.maximum(ua[:, :1], ub[:, :1])
    hi = np.minimum(ua[:, -1:], ub[:, -1:])
    u = lo + (hi - lo) * np.linspace(0, 1, G)[None, :]
    d = _interp_rows(u, ua, wa) - _interp_rows(u, ub, wb)
    l1, l2 = d.max(1) / s2, (-d).max(1) / s2
    return l1 if lobe == 1 else l2 if lobe == 2 else np.minimum(l1, l2)
# --8<-- [end:snm]


def trip_point(v, f):
    """Switching threshold (f(v) = v) of each row of f (decreasing VTC)."""
    g = f - v[None, :]
    k = np.clip((g > 0).sum(1), 1, v.size - 1)       # first index where f < v
    g0 = np.take_along_axis(g, (k - 1)[:, None], 1)[:, 0]
    g1 = np.take_along_axis(g, k[:, None], 1)[:, 0]
    return v[k - 1] + (v[k] - v[k - 1]) * g0 / (g0 - g1)


def sigmas(d: dict) -> np.ndarray:
    """Pelgrom sigma(Vt) [V] of the 6 transistors (pd_L, pg_L, pu_L, pd_R, pg_R, pu_R)."""
    s = [A_VT_N / np.sqrt(d["w_pd"] * L_UM), A_VT_N / np.sqrt(d["w_pg"] * L_UM), A_VT_P / np.sqrt(d["w_pu"] * L_UM)]
    return np.array(s + s)


# --8<-- [start:margins]
def _dv(d, z):
    z = np.atleast_2d(z)
    dv = z * sigmas(d)[None, :]
    return [dv[:, k:k + 1] for k in range(6)]


def read_snm(d: dict, z, vdd: float = VDD, lobe: int | None = None):
    """Read SNM [V] for mismatch samples z (S x 6, standard-normal units). WL = VDD - wl_ud, BL = VDD."""
    c = _dv(d, z)
    v = np.linspace(0, vdd, NV)
    wl = vdd - d.get("wl_ud", 0.0)
    fl = half_vtc(d, v[None, :], wl, vdd, c[0:3], vdd)
    fr = half_vtc(d, v[None, :], wl, vdd, c[3:6], vdd)
    return snm_batch(v, fl, fr, lobe=lobe)


def write_margin(d: dict, z, vdd: float = VDD):
    """Write margin [V] for writing '0' into Q: trip point of the right half minus V_Q with QB = 0,
    full WL and BL = -nbl. Positive = the write succeeds."""
    c = _dv(d, z)
    v = np.linspace(0, vdd, NV)
    qw = half_vtc(d, np.zeros((1, 1)), vdd, -d.get("nbl", 0.0), c[0:3], vdd)[:, 0]
    fr = half_vtc(d, v[None, :], vdd, vdd, c[3:6], vdd)          # QB side (BLB = VDD)
    return trip_point(v, fr) - qw


def margins(d: dict, z, vdd: float = VDD):
    return read_snm(d, z, vdd), write_margin(d, z, vdd)
# --8<-- [end:margins]


def g_read(d, z, vdd=VDD):
    """Read limit state: > 0 passes (SNM of BOTH lobes above S_MIN)."""
    return read_snm(d, z, vdd) - S_MIN


def g_read1(d, z, vdd=VDD):
    """Lobe-1 read limit state (smooth); lobe 2 is its mirror image (swap the two halves)."""
    return read_snm(d, z, vdd, lobe=1) - S_MIN


MIRROR = [3, 4, 5, 0, 1, 2]


def g_write(d, z, vdd=VDD):
    """Write limit state: > 0 passes."""
    return write_margin(d, z, vdd)


def nominal(d: dict, vdd: float = VDD) -> dict:
    """Nominal (no mismatch) metrics: SNM, WM, read current, hold leakage, area."""
    t = tables()
    r, w = margins(d, np.zeros((1, 6)), vdd)
    # read current: Q = 0 side, PD gate at VDD (QB high), BL precharged to VDD: solve I_pg = I_pd for q
    wl = vdd - d.get("wl_ud", 0.0)
    lo, hi = np.zeros(1), np.full(1, vdd)
    for _ in range(40):
        q = 0.5 * (lo + hi)
        f = t.nfet(d["w_pg"], wl, vdd, q) - t.nfet(d["w_pd"], vdd, q, 0.0)
        lo, hi = np.where(f > 0, q, lo), np.where(f > 0, hi, q)
    i_read = float(t.nfet(d["w_pg"], wl, vdd, 0.5 * (lo + hi))[0])
    leak = float(t.pfet(d["w_pu"], vdd, 0.0, vdd) + t.nfet(d["w_pd"], 0.0, vdd, 0.0) + t.nfet(d["w_pg"], 0.0, vdd, 0.0))
    return {"read_snm_mV": 1e3 * float(r[0]), "write_margin_mV": 1e3 * float(w[0]),
            "i_read_uA": 1e6 * i_read, "leak_pA": 1e12 * leak, "area_um2": area(d)}


def area(d: dict) -> float:
    """Toy layout model [um^2]: fixed overhead + active width (logic design rules, not a foundry cell),
    plus an area-equivalent charge for the assist circuits (amortised over a 256-row column)."""
    core = 1.0 + 1.2 * 2 * (d["w_pd"] + d["w_pg"] + d["w_pu"])
    return core + 0.3 * d.get("nbl", 0.0) / 0.1 + 0.1 * d.get("wl_ud", 0.0) / 0.1


# ------------------------------------------------------------------ reliability: beta and IS
# --8<-- [start:hlrf]
RAY_T = np.linspace(0.0, 12.0, 49)     # ray search grid [sigma], 0.25-sigma steps up to the 12-sigma cap


def ray_root(g, d, u, vdd=VDD) -> float:
    """Distance t0 along the unit direction u where g first crosses zero (one batched call)."""
    gt = g(d, RAY_T[:, None] * u[None, :], vdd)
    i = np.flatnonzero(gt <= 0)
    if len(i) == 0:
        return float(RAY_T[-1])                      # no failure within 12 sigma: 'very safe'
    i = int(i[0])
    if i == 0:
        return 0.0                                   # the nominal design already fails
    return float(RAY_T[i - 1] + (RAY_T[i] - RAY_T[i - 1]) * gt[i - 1] / (gt[i - 1] - gt[i]))


def mpfp(g, d, dim=6, iters=12, h=0.2, vdd=VDD, damping=0.5):
    """Most probable failure point: HL-RF (Hasofer-Lind / Rackwitz-Fiessler) with a ray projection.

    g(d, Z) > 0 is 'pass'. Each iteration linearises g at z_k (finite differences, batched) and takes the
    HL-RF step towards the closest point of the linearised boundary (damped after the first step). Plain
    HL-RF oscillates on SRAM limit states, which are flat near the nominal point and then fall off a
    cliff. So the step only sets a *direction*: a batched search along that ray puts the iterate exactly
    on the boundary. Every iterate is then a true boundary point, and the closest one is returned.
    Returns (z*, beta = |z*|, g(z*), n_evals).
    """
    z = np.zeros(dim)
    best_t, best_z = float(RAY_T[-1]), None
    n = 0
    for k in range(iters):
        Z = np.vstack([z, z + h * np.eye(dim)])
        gz = g(d, Z, vdd)
        n += dim + 1
        grad = (gz[1:] - gz[0]) / h
        gn = np.linalg.norm(grad)
        if gn < 1e-9:
            break
        step = (grad @ z - gz[0]) / gn ** 2 * grad          # classic HL-RF update
        if k > 0:
            step = z + damping * (step - z)
        if np.linalg.norm(step) < 1e-9:
            break
        u = step / np.linalg.norm(step)
        t0 = ray_root(g, d, u, vdd)
        n += len(RAY_T)
        z_new = t0 * u
        if t0 < best_t:
            best_t, best_z = t0, z_new
        if t0 == 0.0 or np.linalg.norm(z_new - z) < 0.03:
            z = z_new
            break
        z = z_new
    if best_z is not None:
        z = best_z
    gz = float(g(d, z[None, :], vdd)[0])
    n += 1
    return z, float(np.linalg.norm(z)), gz, n
# --8<-- [end:hlrf]


# --8<-- [start:is]
def importance_sampling(g, d, shifts, n=2000, seed=0, vdd=VDD, batch=2000):
    """Mean-shift IS with an equal-weight mixture of Gaussians N(z*_k, I) (one per failure region).

    Weight of a sample: w(z) = phi(z) / q(z),  q(z) = mean_k phi(z - z*_k).
    For a single shift this is w = exp(-z.z* + |z*|^2/2)."""
    rng = np.random.default_rng(seed)
    S = np.atleast_2d(np.asarray(shifts, float))
    k = rng.integers(0, len(S), n)
    Z = rng.standard_normal((n, S.shape[1])) + S[k]
    fail = np.concatenate([g(d, Z[i:i + batch], vdd) <= 0 for i in range(0, n, batch)])
    # log phi(z) - log q(z), computed stably
    lq = -0.5 * ((Z[:, None, :] - S[None, :, :]) ** 2).sum(-1)          # (n, K)
    lq = np.logaddexp.reduce(lq, axis=1) - np.log(len(S))
    w = np.exp(-0.5 * (Z ** 2).sum(1) - lq)
    x = fail * w
    p = float(x.mean())
    se = float(x.std(ddof=1) / np.sqrt(n))
    return {"p_fail": p, "std_err": se, "n": n, "n_fail_samples": int(fail.sum())}
# --8<-- [end:is]


def monte_carlo(g, d, n=100_000, seed=0, vdd=VDD, batch=4000):
    """Brute-force MC estimate of P[g <= 0] with a binomial standard error."""
    rng = np.random.default_rng(seed)
    k = 0
    for i in range(0, n, batch):
        m = min(batch, n - i)
        k += int((g(d, rng.standard_normal((m, 6)), vdd) <= 0).sum())
    p = k / n
    return {"p_fail": p, "std_err": float(np.sqrt(max(p * (1 - p), 1e-300) / n)), "n": n, "n_fail_samples": k}


def sigma_of(p: float) -> float:
    """Equivalent one-sided sigma of a failure probability."""
    return float(-norm.ppf(p)) if p > 0 else float("inf")


# ------------------------------------------------------------------ one design evaluation
def check_design(x: dict) -> dict:
    out = {}
    for k in NAMES:
        lo, hi, u = SPACE[k]
        if k not in x:
            raise ValueError(f"missing {k}; need {NAMES}")
        v = float(x[k])
        if not (lo - 1e-9 <= v <= hi + 1e-9):
            raise ValueError(f"{k}={v} outside [{lo}, {hi}] {u}")
        out[k] = v
    return out


def evaluate(x: dict, vdd: float = VDD) -> dict:
    """Full evaluation used by every optimiser and agent (~0.1-0.3 s)."""
    d = check_design(x)
    m = nominal(d, vdd)
    zr, br, _, nr = mpfp(g_read1, d, vdd=vdd)
    zw, bw, _, nw = mpfp(g_write, d, vdd=vdd)
    m.update(beta_read=br, beta_write=bw, z_read=zr.tolist(), z_write=zw.tolist())
    v = {"beta_read": (SPEC["beta_read_min"] - br) / 1.0, "beta_write": (SPEC["beta_write_min"] - bw) / 1.0,
         "i_read": (SPEC["i_read_min_uA"] - m["i_read_uA"]) / 2.0, "leak": np.log10(m["leak_pA"] / SPEC["leak_max_pA"]) / 0.1}
    m["violations"] = {k: float(val) for k, val in v.items()}
    m["feasible"] = all(val <= 0 for val in v.values())
    m["score"] = float(m["area_um2"] + 2.0 * sum(max(0.0, val) for val in v.values()))   # minimise
    return m
