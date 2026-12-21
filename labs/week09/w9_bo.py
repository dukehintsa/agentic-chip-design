"""Week 9: hand-written Bayesian optimisation (GP + constrained expected improvement) and random search.

Everything works in the unit hypercube u in [0,1]^d; `w9_device.from_unit` maps to physical units.

Constrained EI (Gardner et al., ICML 2014; Gelbart et al., UAI 2014):
    a(u) = EI_f(u) * prod_k P[c_k(u) <= 0]
with independent GPs for the objective f = Ion and every constraint c_k (normalised violation).
Before any feasible point exists, a(u) = prod_k P[c_k(u) <= 0] (find the feasible region first).
Batch suggestions use the 'kriging believer' heuristic: pretend the GP mean was observed, refit,
pick the next point.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
from scipy.stats import norm, qmc
from sklearn.exceptions import ConvergenceWarning
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel

import w9_device as dev

CONSTRAINTS = ("ioff", "ss", "dibl")
warnings.filterwarnings("ignore", category=ConvergenceWarning)   # thread-safe global filter


@dataclass
class History:
    """All evaluations of one optimisation run (shared by random search, BO and the LLM agent)."""
    budget: int = 30
    trials: list = field(default_factory=list)      # dicts: x, u, metrics, source

    def add(self, x: dict, m: dict, source: str):
        self.trials.append({"i": len(self.trials) + 1, "x": x, "u": dev.to_unit(x), "m": m, "source": source})

    @property
    def n(self) -> int:
        return len(self.trials)

    @property
    def left(self) -> int:
        return self.budget - self.n

    def best(self):
        """Best feasible trial (max Ion); if none feasible, the one with the highest penalised score."""
        if not self.trials:
            return None
        feas = [t for t in self.trials if t["m"]["feasible"]]
        pool = feas or self.trials
        return max(pool, key=lambda t: t["m"]["score"])

    def curve(self) -> np.ndarray:
        """Best FEASIBLE Ion [uA/um] after each evaluation (NaN until the first feasible design)."""
        out, b = [], np.nan
        for t in self.trials:
            if t["m"]["feasible"]:
                b = t["m"]["ion_uA_per_um"] if np.isnan(b) else max(b, t["m"]["ion_uA_per_um"])
            out.append(b)
        return np.array(out)

    def arrays(self):
        U = np.array([t["u"] for t in self.trials])
        f = np.array([t["m"]["ion_uA_per_um"] for t in self.trials])
        C = np.array([[t["m"]["violations"][k] for k in CONSTRAINTS] for t in self.trials])
        feas = np.array([t["m"]["feasible"] for t in self.trials])
        return U, f, C, feas


def evaluate(h: History, x: dict, source: str) -> dict:
    m = dev.simulate(x)
    h.add(dev.check_params(x), m, source)
    return m


# ------------------------------------------------------------------ random search
def random_search(budget: int = 30, seed: int = 0) -> History:
    rng = np.random.default_rng(seed)
    h = History(budget)
    for _ in range(budget):
        evaluate(h, dev.from_unit(rng.random(len(dev.NAMES))), "random")
    return h


# ------------------------------------------------------------------ GP-BO
# --8<-- [start:gp]
def make_gp(seed: int = 0, d: int | None = None) -> GaussianProcessRegressor:
    d = d or len(dev.NAMES)
    k = ConstantKernel(1.0, (1e-2, 1e2)) * Matern(length_scale=np.full(d, 0.3), length_scale_bounds=(0.03, 5.0),
                                                  nu=2.5) + WhiteKernel(1e-4, (1e-8, 1e-1))
    return GaussianProcessRegressor(kernel=k, normalize_y=True, n_restarts_optimizer=2, random_state=seed)


def fit_gps(U, f, C, seed=0):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        gf = make_gp(seed, U.shape[1]).fit(U, f)
        gcs = [make_gp(seed, U.shape[1]).fit(U, np.clip(C[:, k], -3, 3)) for k in range(C.shape[1])]
    return gf, gcs


def expected_improvement(mu, sd, best, xi=0.01):
    """EI for maximisation: E[max(f - best - xi, 0)] under f ~ N(mu, sd^2)."""
    sd = np.maximum(sd, 1e-9)
    z = (mu - best - xi) / sd
    return (mu - best - xi) * norm.cdf(z) + sd * norm.pdf(z)


def acquisition(Ucand, gf, gcs, best_feasible):
    pf = np.ones(len(Ucand))
    for g in gcs:
        m, s = g.predict(Ucand, return_std=True)
        pf *= norm.cdf(-m / np.maximum(s, 1e-9))
    if best_feasible is None:
        return pf
    m, s = gf.predict(Ucand, return_std=True)
    return expected_improvement(m, s, best_feasible, xi=0.01 * max(abs(best_feasible), 1.0)) * pf
# --8<-- [end:gp]


def candidates(U, rng, n_global=2048, n_local=1024, best_u=None):
    """Random global candidates plus Gaussian perturbations of the incumbent (cheap acquisition search)."""
    g = qmc.Sobol(d=U.shape[1], seed=rng).random(n_global)
    if best_u is None:
        return g
    loc = np.clip(best_u + rng.normal(0, 0.06, (n_local, U.shape[1])), 0, 1)
    return np.vstack([g, loc])


def suggest(h: History, q: int = 1, seed: int = 0) -> list[dict]:
    """Fit GPs to the history and return q suggestions (kriging believer for q > 1)."""
    rng = np.random.default_rng(seed + 1000 * h.n)
    U, f, C, feas = h.arrays()
    out = []
    for _ in range(q):
        gf, gcs = fit_gps(U, f, C, seed)
        bf = float(f[feas].max()) if feas.any() else None
        best_u = U[np.argmax(np.where(feas, f, -np.inf))] if feas.any() else U[np.argmax(f - 300 * np.clip(C, 0, None).sum(1))]
        cand = candidates(U, rng, best_u=best_u)
        a = acquisition(cand, gf, gcs, bf)
        u = cand[int(np.argmax(a))]
        out.append({"x": dev.from_unit(u), "acq": float(a.max()),
                    "pred_ion_uA_per_um": float(gf.predict(u[None])[0]),
                    "p_feasible": float(np.prod([norm.cdf(-g.predict(u[None], return_std=True)[0][0] /
                                                          max(g.predict(u[None], return_std=True)[1][0], 1e-9))
                                                 for g in gcs]))})
        # kriging believer: append the predicted values as if observed
        U = np.vstack([U, u])
        f = np.append(f, gf.predict(u[None])[0])
        C = np.vstack([C, [g.predict(u[None])[0] for g in gcs]])
        feas = np.append(feas, bool(np.all(C[-1] <= 0)))
    return out


def initial_design(n: int, seed: int) -> list[dict]:
    return [dev.from_unit(u) for u in qmc.LatinHypercube(d=len(dev.NAMES), seed=seed).random(n)]


def bo_run(budget: int = 30, n_init: int = 6, seed: int = 0) -> History:
    h = History(budget)
    for x in initial_design(n_init, seed):
        evaluate(h, x, "init")
    while h.left > 0:
        evaluate(h, suggest(h, 1, seed)[0]["x"], "bo")
    return h
