"""MIT virtual-source (VS) compact model + parameter extraction (Week 3, part a).

Pure numpy/scipy so it can be unit-tested without any EDA tool.

Model (Khakifirooz, Nayfeh & Antoniadis, IEEE T-ED 56(8), 2009), per unit width:

    Id/W  = Qix0 * vx0 * Fs
    Qix0  = Cinv * n*phit * ln(1 + exp((Vgs' - (Vt0 - delta*Vds' - alpha*phit*Ff)) / (n*phit)))
    Ff    = 1 / (1 + exp((Vgs' - (Vt0 - delta*Vds' - alpha*phit/2)) / (alpha*phit)))
    Fs    = (Vds'/Vdsat) / (1 + (Vds'/Vdsat)**beta)**(1/beta)
    Vdsat = vx0*Lg/mu * (1 - Ff) + phit * Ff
    Vgs'  = Vgs - Id*Rs,  Vds' = Vds - 2*Id*Rs      (symmetric source/drain resistance)

Units used throughout: V, A/um for current, Ohm*um for Rs, cm/s for vx0, cm^2/Vs for mu,
F/cm^2 for Cinv, nm for Lg.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, asdict, field
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

KB_Q = 8.617333262e-5  # Boltzmann constant / q  [V/K]


@dataclass
class VSParams:
    vt0: float = 0.42        # threshold voltage at Vds=0 [V]
    n: float = 1.30          # subthreshold ideality  (SS = n*phit*ln10)
    delta: float = 0.10      # DIBL coefficient [V/V]
    vx0: float = 0.9e7       # virtual-source injection velocity [cm/s]
    mu: float = 200.0        # low-field mobility [cm^2/Vs]
    rs: float = 80.0         # source (= drain) resistance [Ohm*um]
    # fixed (not fitted by default)
    cinv: float = 1.8e-6     # inversion capacitance [F/cm^2]
    lg: float = 30.0         # gate length [nm]
    beta: float = 1.8        # saturation-transition exponent
    alpha: float = 3.5       # Vt shift between weak and strong inversion (in phit units)
    temp: float = 300.0      # temperature [K]

    @property
    def phit(self) -> float:
        return KB_Q * self.temp

    @property
    def ss_mV_dec(self) -> float:
        return 1e3 * self.n * self.phit * np.log(10)


FIT_NAMES = ("vt0", "n", "delta", "vx0", "mu", "rs")


# --8<-- [start:intrinsic]
def _intrinsic(vgs, vds, p: VSParams):
    """Intrinsic VS current in A/um (no series resistance)."""
    phit = p.phit
    vt = p.vt0 - p.delta * vds
    ff = 1.0 / (1.0 + np.exp(np.clip((vgs - (vt - p.alpha * phit / 2)) / (p.alpha * phit), -60, 60)))
    eta = (vgs - (vt - p.alpha * phit * ff)) / (p.n * phit)
    qix0 = p.cinv * p.n * phit * np.logaddexp(0.0, eta)          # C/cm^2, overflow-safe softplus
    vdsats = p.vx0 * (p.lg * 1e-7) / p.mu                        # V
    vdsat = vdsats * (1 - ff) + phit * ff
    x = np.maximum(vds, 0.0) / vdsat
    fs = x / (1.0 + x ** p.beta) ** (1.0 / p.beta)
    return qix0 * p.vx0 * fs * 1e-4                              # A/cm -> A/um


def vs_current(vgs, vds, p: VSParams, iters: int = 60):
    """Id [A/um] including source/drain resistance, solved by vectorised bisection.

    f(I) = I - I_int(Vgs - I*Rs, Vds - 2*I*Rs) is monotonically increasing in I, so bisection on
    [0, I_int(Vgs, Vds)] always converges (60 halvings ~ 1e-18 relative).
    """
    vgs, vds = np.broadcast_arrays(np.asarray(vgs, float), np.asarray(vds, float))
    hi = _intrinsic(vgs, vds, p)
    if p.rs <= 0:
        return hi
    lo = np.zeros_like(hi)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        f = mid - _intrinsic(vgs - mid * p.rs, vds - 2 * mid * p.rs, p)
        hi = np.where(f > 0, mid, hi)
        lo = np.where(f > 0, lo, mid)
    return 0.5 * (lo + hi)


# --8<-- [end:intrinsic]


# ------------------------------------------------------------------ data I/O
def make_reference_data(path: Path | None = None, seed: int = 3, noise: float = 0.03):
    """Synthetic 'measured' Id-Vg: VS model with known parameters + 3 % log-normal noise.

    This is the dataset shipped in labs/week03/data/ so the lab runs even if Week 2 output is
    missing. The true parameters are VSParams() defaults (see TRUE_PARAMS).
    """
    p = VSParams()
    vg = np.round(np.arange(0.0, 0.9001, 0.02), 4)
    rows = []
    rng = np.random.default_rng(seed)
    for vd in (0.05, 0.7):
        i = vs_current(vg, vd, p) * np.exp(noise * rng.standard_normal(vg.size))
        rows += [(g, vd, c) for g, c in zip(vg, i)]
    if path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="") as f:
            f.write("# Synthetic Id-Vg: MIT VS model, params = VSParams() defaults in vsmodel.py, "
                    f"{noise*100:.0f}% log-normal noise, seed={seed}\n")
            w = csv.writer(f)
            w.writerow(["vg", "vd", "id_A_per_um"])
            for r in rows:
                w.writerow([f"{r[0]:.4f}", f"{r[1]:.4f}", f"{r[2]:.6e}"])
    a = np.array(rows)
    return a[:, 0], a[:, 1], a[:, 2]


TRUE_PARAMS = VSParams()

_UNIT_SCALE = {"a_per_um": 1.0, "a/um": 1.0, "aperum": 1.0, "a_per_m": 1e-6, "a/m": 1e-6,
               "ua_per_um": 1e-6, "ua/um": 1e-6, "ma_per_um": 1e-3, "a_per_cm": 1e-4, "a": None}


def load_idvg(path: Path, width_um: float = 1.0):
    """Load an Id-Vg CSV with flexible column names (vg/vgs, vd/vds, id*), return (vg, vd, id[A/um]).

    Unit is inferred from the id column suffix: id_A_per_um, id_A_per_m, id_uA_per_um, id_A (then
    divided by width_um). Lines starting with '#' are ignored. Missing vd -> assumed 0.05 V.
    """
    lines = [ln for ln in Path(path).read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    rdr = csv.reader(lines)
    header = [h.strip().lower() for h in next(rdr)]
    data = np.array([[float(x) for x in r] for r in rdr if r], dtype=float)

    def col(prefixes):
        for i, h in enumerate(header):
            if any(h == p or h.startswith(p + "_") or h.startswith(p + " ") or h.startswith(p + "[")
                   or h.startswith(p + "(") for p in prefixes):
                return i
        return None

    ig, idd, ii = col(["vg", "vgs", "v_g"]), col(["vd", "vds", "v_d"]), col(["id", "ids", "i_d", "i"])
    if ig is None or ii is None:
        raise ValueError(f"cannot find vg/id columns in {header}")
    name = header[ii]
    unit = name.split("_", 1)[1] if "_" in name else "a_per_um"
    unit = unit.replace("[", "").replace("]", "").replace("(", "").replace(")", "")
    scale = _UNIT_SCALE.get(unit, 1.0)
    if scale is None:
        scale = 1.0 / width_um
    vg = data[:, ig]
    vd = data[:, idd] if idd is not None else np.full_like(vg, 0.05)
    cur = np.abs(data[:, ii]) * scale
    keep = cur > 0
    return vg[keep], vd[keep], cur[keep]


# ------------------------------------------------------------- extraction
def vt_constant_current(vg, id_, icc=1e-6):
    """Vt at which Id crosses icc [A/um] (log-interpolated). NaN if never crossed."""
    o = np.argsort(vg)
    vg, lg = vg[o], np.log10(id_[o])
    if not (lg.min() < np.log10(icc) < lg.max()):
        return float("nan")
    k = np.argmax(lg >= np.log10(icc))
    return float(np.interp(np.log10(icc), lg[k - 1:k + 1], vg[k - 1:k + 1]))


def vt_max_gm(vg, id_, vd):
    """Linear-extrapolation Vt at max transconductance (use at low Vd): Vt = Vg* - Id*/gm* - Vd/2."""
    o = np.argsort(vg)
    vg, id_ = vg[o], id_[o]
    gm = np.gradient(id_, vg)
    k = int(np.argmax(gm))
    return float(vg[k] - id_[k] / gm[k] - vd / 2)


def subthreshold_swing(vg, id_, floor=1e-12):
    """Minimum dVg/dlog10(Id) in mV/dec over points above `floor`."""
    o = np.argsort(vg)
    vg, id_ = vg[o], id_[o]
    m = id_ > floor
    s = np.diff(vg[m]) / np.diff(np.log10(id_[m]))
    s = s[s > 0]
    # median of the 3 smallest to be robust to noise
    return float(1e3 * np.median(np.sort(s)[:3])) if s.size else float("nan")


def extract_metrics(vg, vd, id_, icc=1e-6):
    """Textbook figures of merit from Id-Vg families."""
    vds = np.unique(vd)
    lo, hi = vds.min(), vds.max()
    ml, mh = vd == lo, vd == hi
    out = {"vd_lin": float(lo), "vd_sat": float(hi), "icc_A_per_um": icc}
    out["vt_cc_lin"] = vt_constant_current(vg[ml], id_[ml], icc)
    out["vt_cc_sat"] = vt_constant_current(vg[mh], id_[mh], icc)
    out["vt_gm_lin"] = vt_max_gm(vg[ml], id_[ml], lo)
    out["ss_mV_dec"] = subthreshold_swing(vg[mh], id_[mh])
    out["dibl_mV_V"] = (1e3 * (out["vt_cc_lin"] - out["vt_cc_sat"]) / (hi - lo)) if hi > lo else float("nan")
    out["ion_A_per_um"] = float(id_[mh][np.argmax(vg[mh])])
    out["ioff_A_per_um"] = float(id_[mh][np.argmin(vg[mh])])
    return out


# ---------------------------------------------------------------- fitting
@dataclass
class FitResult:
    params: VSParams
    init: VSParams
    metrics: dict = field(default_factory=dict)
    rms_log_sub_dec: float = float("nan")    # RMS log10 error, subthreshold points
    mean_pct_on: float = float("nan")        # mean |%| error, on-state points
    ion_pct: float = float("nan")            # % error of Ion (max Vg, max Vd)
    nfev: int = 0

    def as_dict(self):
        d = {k: v for k, v in asdict(self).items() if k not in ("params", "init")}
        d["params"] = {k: getattr(self.params, k) for k in FIT_NAMES}
        d["fixed"] = {k: getattr(self.params, k) for k in ("cinv", "lg", "beta", "alpha", "temp")}
        d["ss_model_mV_dec"] = self.params.ss_mV_dec
        return d


def initial_guess(vg, vd, id_, base: VSParams) -> VSParams:
    """Physics-based starting point from the textbook extraction (the 'strategy' of the lecture)."""
    m = extract_metrics(vg, vd, id_)
    p = VSParams(**{**asdict(base)})
    n = m["ss_mV_dec"] / (1e3 * p.phit * np.log(10))
    p.n = float(np.clip(n if np.isfinite(n) else 1.3, 1.0, 3.0))
    d = m["dibl_mV_V"] / 1e3
    p.delta = float(np.clip(d if np.isfinite(d) else 0.05, 0.0, 0.4))
    vt = m["vt_gm_lin"]
    p.vt0 = float(np.clip(vt if np.isfinite(vt) else 0.4, -0.2, 1.2))
    # strong inversion: Ion ~ Cinv*(Vg - Vt_sat)*vx0  ->  vx0 first guess (ignores Rs, so low)
    od = max(vg.max() - (p.vt0 - p.delta * m["vd_sat"]), 0.1)
    p.vx0 = float(np.clip(m["ion_A_per_um"] / (1e-4 * p.cinv * od), 2e6, 4e7))
    p.mu, p.rs = 300.0, 50.0            # generic starting values; the fit decides
    return p


def error_metrics(vg, vd, id_, p: VSParams, vt_split: float):
    im = vs_current(vg, vd, p)
    sub = vg < vt_split
    on = vg >= vt_split + 0.2
    rms = float(np.sqrt(np.mean(np.log10(im[sub] / id_[sub]) ** 2))) if sub.any() else float("nan")
    pct = float(100 * np.mean(np.abs(im[on] / id_[on] - 1))) if on.any() else float("nan")
    k = np.lexsort((vg, vd))[-1]  # max vd, then max vg
    ion = float(100 * (im[k] / id_[k] - 1))
    return rms, pct, ion


def fit_vs(vg, vd, id_, base: VSParams | None = None, w_lin: float = 3.0,
           fit_names=FIT_NAMES) -> FitResult:
    """Least-squares fit with a mixed objective.

    residuals = [ log10(Im/Id)                     for every point    ]  -> subthreshold + Vt
                [ w_lin*(Im - Id)/max(Id at that Vd) for Vg > Vt + 0.1 ]  -> on-state, Rs, vx0
    """
    vg, vd, id_ = map(lambda a: np.asarray(a, float), (vg, vd, id_))
    base = base or VSParams()
    p0 = initial_guess(vg, vd, id_, base)
    imax = np.array([id_[vd == v].max() for v in vd])
    on = vg > p0.vt0 + 0.1

    lb = dict(vt0=-0.3, n=1.0, delta=0.0, vx0=1e6, mu=10.0, rs=0.0)
    ub = dict(vt0=1.2, n=3.0, delta=0.5, vx0=5e7, mu=2000.0, rs=2000.0)
    scale = dict(vt0=0.1, n=0.1, delta=0.05, vx0=1e6, mu=50.0, rs=50.0)
    names = list(fit_names)

    def unpack(x):
        q = VSParams(**asdict(p0))
        for nm, v in zip(names, x):
            setattr(q, nm, float(v))
        return q

    # --8<-- [start:fit_resid]
    def resid(x):
        im = vs_current(vg, vd, unpack(x))
        r1 = np.log10(np.maximum(im, 1e-30) / id_)
        r2 = w_lin * (im[on] - id_[on]) / imax[on]
        return np.concatenate([r1, r2])

    # --8<-- [end:fit_resid]
    x0 = np.array([np.clip(getattr(p0, nm), lb[nm], ub[nm]) for nm in names])
    sol = least_squares(resid, x0, bounds=([lb[n] for n in names], [ub[n] for n in names]),
                        x_scale=[scale[n] for n in names], method="trf", max_nfev=400)
    pf = unpack(sol.x)
    res = FitResult(params=pf, init=p0, metrics=extract_metrics(vg, vd, id_), nfev=int(sol.nfev))
    res.rms_log_sub_dec, res.mean_pct_on, res.ion_pct = error_metrics(vg, vd, id_, pf, pf.vt0)
    return res


# ------------------------------------------------------------- Verilog-A
def verilog_a(p: VSParams, module: str = "vs_nfet") -> str:
    """Emit a Verilog-A module of the fitted model (for OpenVAF/OSDI or a commercial simulator).

    Not compiled in this course environment; it is a faithful transcription of `_intrinsic` with
    explicit internal source/drain nodes carrying Rs/W.
    """
    return f"""// {module}: MIT virtual-source model, parameters fitted in Week 3 (labs/week03/fit_compact.py)
// Units: W, Lg in metres; Rs in Ohm*m (= Ohm*um * 1e-6); Cinv in F/m^2; vx0 in m/s; mu in m^2/Vs.
`include "constants.vams"
`include "disciplines.vams"

module {module}(d, g, s, b);
  inout d, g, s, b;
  electrical d, g, s, b, di, si;

  parameter real W     = 1e-6               from (0:inf);
  parameter real Lg    = {p.lg*1e-9:.4e}        from (0:inf);
  parameter real Cinv  = {p.cinv*1e4:.4e}        from (0:inf);   // F/m^2
  parameter real vt0   = {p.vt0:.5f};
  parameter real n0    = {p.n:.5f}              from [1:inf);
  parameter real delta = {p.delta:.5f}            from [0:1);
  parameter real vx0   = {p.vx0*1e-2:.5e}        from (0:inf);   // m/s
  parameter real mu    = {p.mu*1e-4:.5e}        from (0:inf);   // m^2/Vs
  parameter real Rs0   = {p.rs*1e-6:.5e}        from [0:inf);   // Ohm*m
  parameter real beta  = {p.beta:.3f};
  parameter real alpha = {p.alpha:.3f};

  real phit, vgsi, vdsi, vt, ff, eta, qix0, vdsat, x, fs, ids, Rs;

  analog begin
    phit  = $vt($temperature);
    Rs    = max(Rs0 / W, 1e-3);
    vgsi  = V(g, si);
    vdsi  = V(di, si);
    vt    = vt0 - delta * vdsi;
    ff    = 1.0 / (1.0 + limexp((vgsi - (vt - alpha * phit / 2.0)) / (alpha * phit)));
    eta   = (vgsi - (vt - alpha * phit * ff)) / (n0 * phit);
    qix0  = Cinv * n0 * phit * ln(1.0 + limexp(eta));
    vdsat = vx0 * Lg / mu * (1.0 - ff) + phit * ff;
    x     = vdsi / vdsat;
    fs    = x / pow(1.0 + pow(abs(x), beta), 1.0 / beta);
    ids   = W * qix0 * vx0 * fs;
    I(di, si) <+ ids;
    I(d, di)  <+ V(d, di) / Rs;
    I(si, s)  <+ V(si, s) / Rs;
  end
endmodule
"""
