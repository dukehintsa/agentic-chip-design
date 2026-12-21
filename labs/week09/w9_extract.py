#!/usr/bin/env python3
"""Week 9 part (b): error-bounded compact-model extraction -- Week 3 fit vs a rule ladder vs an LLM agent.

The Week 3 extraction (`vsmodel.fit_vs`: textbook initial guess, then one bounded least-squares fit of
vt0, n, delta, vx0, mu, rs) is the deterministic baseline. Here the extraction becomes a closed loop
with an explicit acceptance test:

    PASS  <=>  RMS log10 error in subthreshold < 0.05 dec  AND  mean |error| in on-state < 3 %

and a budget of fit calls. The agent controls the *procedure* (which stage to fit, which parameters
are free, bounds, initial values, the on-state weight); it can never change the data or the metric.

Datasets (first match wins for each):
  reference : labs/week03/data/idvg_reference.csv (synthetic VS data, known answer)
  nanosheet : runs/week02/idvg.csv, else the shipped copy labs/week09/data/nanosheet_idvg.csv
  sky130    : runs/week03/sky130_nfet_idvg.csv, else labs/week09/data/sky130_nfet_idvg.csv (BSIM4 golden)

    python labs/week09/w9_extract.py            # all datasets, baselines + LLM agent (3 seeds)
    python labs/week09/w9_extract.py --no-llm   # baselines only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week03"))
import vsmodel as vs  # noqa: E402
import w9_style as style  # noqa: E402
from w9_agentkit import WindowedLLM  # noqa: E402
from acd.agent import Agent  # noqa: E402
from acd.eda import RUNS, run_dir  # noqa: E402
from acd.tools import ToolError, ToolRegistry  # noqa: E402

RMS_MAX, ON_MAX = 0.05, 3.0           # acceptance thresholds: dec, %
PARAMS = ("vt0", "n", "delta", "vx0", "mu", "rs", "alpha", "beta", "cinv")
LB = dict(vt0=-0.3, n=1.0, delta=0.0, vx0=1e6, mu=10.0, rs=0.0, alpha=1.0, beta=1.2, cinv=0.3e-6)
UB = dict(vt0=1.2, n=3.0, delta=0.5, vx0=5e7, mu=2000.0, rs=2000.0, alpha=8.0, beta=4.0, cinv=4e-6)
SUB_P, ON_P = ("vt0", "n", "delta", "alpha"), ("vx0", "mu", "rs", "beta", "cinv")


def datasets() -> dict:
    out = {"reference": (REPO / "labs/week03/data/idvg_reference.csv", vs.VSParams())}
    w2 = RUNS / "week02" / "idvg.csv"
    base = vs.VSParams(lg=16.0, cinv=2.365e-6)
    meta = w2.with_suffix(".json")
    if w2.exists() and meta.exists():
        md = json.loads(meta.read_text())
        base = vs.VSParams(lg=float(md.get("lg_nm", 16.0)), cinv=float(md.get("cinv_F_per_cm2", 2.365e-6)))
    out["nanosheet"] = (w2 if w2.exists() else HERE / "data" / "nanosheet_idvg.csv", base)
    s3 = RUNS / "week03" / "sky130_nfet_idvg.csv"
    out["sky130"] = (s3 if s3.exists() else HERE / "data" / "sky130_nfet_idvg.csv", vs.VSParams(lg=150.0, cinv=0.75e-6))
    return out


# --8<-- [start:session]
@dataclass
class Session:
    """The extraction state the tools act on. Metric and data are fixed; the procedure is not."""
    vg: np.ndarray
    vd: np.ndarray
    id_: np.ndarray
    base: vs.VSParams
    budget: int = 8                                  # fit calls
    p: vs.VSParams = None
    lb: dict = field(default_factory=lambda: dict(LB))
    ub: dict = field(default_factory=lambda: dict(UB))
    free: set = field(default_factory=lambda: {"vt0", "n", "delta", "vx0", "mu", "rs"})
    w_lin: float = 3.0
    fits: int = 0
    log: list = field(default_factory=list)

    def __post_init__(self):
        self.p0 = vs.initial_guess(self.vg, self.vd, self.id_, self.base)
        self.p = vs.VSParams(**asdict(self.p0))
        self.vt_split = self.p0.vt0                  # fixed region split: the metric cannot be gamed
        self.imax = np.array([self.id_[self.vd == v].max() for v in self.vd])

    # ---- metric (identical for every method)
    def errors(self, p: vs.VSParams | None = None) -> dict:
        rms, pct, ion = vs.error_metrics(self.vg, self.vd, self.id_, p or self.p, self.vt_split)
        return {"rms_log_sub_dec": rms, "mean_pct_on": pct, "ion_pct": ion,
                "pass": bool(rms < RMS_MAX and pct < ON_MAX)}

    def at_bounds(self) -> list:
        out = []
        for k in self.free:
            v, lo, hi = getattr(self.p, k), self.lb[k], self.ub[k]
            tol = 1e-3 * (hi - lo)
            if v - lo < tol:
                out.append(f"{k} at lower bound {lo:g}")
            elif hi - v < tol:
                out.append(f"{k} at upper bound {hi:g}")
        return out

    def fit(self, stage: str) -> dict:
        if self.fits >= self.budget:
            raise ValueError("fit budget exhausted")
        names = {"subthreshold": [k for k in SUB_P if k in self.free],
                 "onstate": [k for k in ON_P if k in self.free],
                 "all": [k for k in PARAMS if k in self.free]}[stage]
        if not names:
            raise ValueError(f"no free parameters for stage {stage}; free = {sorted(self.free)}")
        vg, vd, id_ = self.vg, self.vd, self.id_
        sub = vg < self.vt_split + 0.1
        on = vg > self.vt_split + 0.1
        base = vs.VSParams(**asdict(self.p))

        def unpack(x):
            q = vs.VSParams(**asdict(base))
            for k, v in zip(names, x):
                setattr(q, k, float(v))
            return q

        def resid(x):
            im = vs.vs_current(vg, vd, unpack(x))
            r_log = np.log10(np.maximum(im, 1e-30) / id_)
            r_on = (im[on] - id_[on]) / self.imax[on]
            if stage == "subthreshold":
                return r_log[sub]
            if stage == "onstate":
                return r_on
            return np.concatenate([r_log, self.w_lin * r_on])

        x0 = np.array([np.clip(getattr(self.p, k), self.lb[k], self.ub[k]) for k in names])
        sol = least_squares(resid, x0, bounds=([self.lb[k] for k in names], [self.ub[k] for k in names]),
                            x_scale="jac", max_nfev=300)
        self.p = unpack(sol.x)
        self.fits += 1
        e = self.errors()
        self.log.append({"fit": self.fits, "stage": stage, "free": names, "w_lin": self.w_lin, **e})
        return e
# --8<-- [end:session]


# ------------------------------------------------------------------ baselines
def week3_baseline(ds) -> dict:
    """Week 3: vsmodel.fit_vs exactly as in Lab 3 (one call), scored with the same metric."""
    vg, vd, id_ = vs.load_idvg(ds[0])
    s = Session(vg, vd, id_, ds[1])
    r = vs.fit_vs(vg, vd, id_, base=ds[1])
    s.p = r.params
    return {"fits": 1, **s.errors(), "params": {k: getattr(r.params, k) for k in PARAMS}}


# --8<-- [start:ladder]
LADDER = [("all", None), ("all", "alpha"), ("all", "beta"), ("subthreshold", None), ("onstate", None),
          ("all", "cinv"), ("all", None), ("all", None)]


def rule_ladder(ds, budget: int = 8) -> dict:
    """Non-LLM closed loop: free one extra parameter at a time until PASS or budget is used."""
    vg, vd, id_ = vs.load_idvg(ds[0])
    s = Session(vg, vd, id_, ds[1], budget=budget)
    e = {"pass": False}
    for stage, extra in LADDER[:budget]:
        if extra:
            s.free.add(extra)
        e = s.fit(stage)
        if e["pass"]:
            break
    return {"fits": s.fits, **e, "free": sorted(s.free), "params": {k: getattr(s.p, k) for k in PARAMS},
            "log": s.log}
# --8<-- [end:ladder]


# ------------------------------------------------------------------ agent tools
def r3(d: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}


# --8<-- [start:tools]
def make_tools(s: Session) -> ToolRegistry:
    reg = ToolRegistry()

    def status(e):
        return {**r3(e), "fits_left": s.budget - s.fits, "free": sorted(s.free),
                "at_bounds": s.at_bounds(), "w_lin": s.w_lin,
                "params": {k: float(f"{getattr(s.p, k):.4g}") for k in PARAMS},
                "targets": {"rms_log_sub_dec": f"< {RMS_MAX}", "mean_pct_on": f"< {ON_MAX}"}}

    @reg.tool
    def fit_stage(stage: str) -> dict:
        """Run one least-squares fit of the free parameters (uses 1 fit from the budget) and return the errors.

        Args:
            stage: 'subthreshold' (vt0, n, delta, alpha; log error below Vt), 'onstate' (vx0, mu, rs, beta, cinv; on-state error) or 'all' (every free parameter, mixed objective)
        """
        if stage not in ("subthreshold", "onstate", "all"):
            raise ToolError("stage must be 'subthreshold', 'onstate' or 'all'")
        if s.fits >= s.budget:
            raise ToolError("Fit budget exhausted. Reply FINAL: with the current errors and whether they PASS.")
        try:
            e = s.fit(stage)
        except ValueError as ex:
            raise ToolError(str(ex))
        return status(e)

    @reg.tool
    def check_error() -> dict:
        """Return the current fit errors, PASS/FAIL against the targets, free parameters and any parameter stuck at a bound."""
        return status(s.errors())

    @reg.tool
    def set_free(param: str, free: bool) -> dict:
        """Free (fit) or fix a model parameter. alpha, beta and cinv are fixed by default.

        Args:
            param: one of vt0, n, delta, vx0, mu, rs, alpha, beta, cinv
            free: true to fit it, false to keep it fixed
        """
        if param not in PARAMS:
            raise ToolError(f"unknown param {param!r}; use one of {list(PARAMS)}")
        (s.free.add if free else s.free.discard)(param)
        return {"free": sorted(s.free)}

    @reg.tool
    def set_bounds(param: str, lower: float, upper: float) -> dict:
        """Change the allowed range of a parameter (the fit cannot leave it).

        Args:
            param: parameter name
            lower: new lower bound
            upper: new upper bound
        """
        if param not in PARAMS:
            raise ToolError(f"unknown param {param!r}")
        if not lower < upper:
            raise ToolError("need lower < upper")
        if param == "n" and lower < 1.0:
            raise ToolError("n < 1 is unphysical (SS below 60 mV/dec at 300 K)")
        s.lb[param], s.ub[param] = float(lower), float(upper)
        setattr(s.p, param, float(np.clip(getattr(s.p, param), lower, upper)))
        return {"param": param, "lower": lower, "upper": upper, "value": getattr(s.p, param)}

    @reg.tool
    def set_initial(param: str, value: float) -> dict:
        """Set the starting value of a parameter for the next fit.

        Args:
            param: parameter name
            value: new value (clipped to the bounds)
        """
        if param not in PARAMS:
            raise ToolError(f"unknown param {param!r}")
        setattr(s.p, param, float(np.clip(value, s.lb[param], s.ub[param])))
        return {"param": param, "value": getattr(s.p, param)}

    @reg.tool
    def set_weight(w_lin: float) -> dict:
        """Set the on-state weight of the 'all' stage (default 3; larger favours on-state accuracy over subthreshold).

        Args:
            w_lin: weight between 0.1 and 30
        """
        s.w_lin = float(np.clip(w_lin, 0.1, 30))
        return {"w_lin": s.w_lin}
    return reg
# --8<-- [end:tools]


GOAL = """Extract MIT virtual-source compact-model parameters for the Id-Vg dataset '{name}'.
Acceptance: rms_log_sub_dec < {rms} AND mean_pct_on < {on} (both from check_error / fit_stage).
Budget: {budget} calls of fit_stage. Other tools are free.
Start with check_error, then fit_stage('all'). If it does not PASS, diagnose: a parameter stuck at a
bound means the model needs another degree of freedom or a wider range. alpha (weak/strong inversion
transition), beta (saturation sharpness) and cinv are fixed by default; set_free can release them.
Then fit again. Stop as soon as the result PASSES, or when fits_left is 0, or when you judge the
targets unreachable. Reply 'FINAL:' with PASS or FAIL and the two error numbers. Never claim PASS
unless the last check says pass=true."""


def claimed(text: str):
    """What the agent's final answer claims: True (PASS), False (FAIL) or None (no verdict)."""
    t = text.upper()
    i, j = t.find("PASS"), t.find("FAIL")
    if i < 0 and j < 0:
        return None
    return j < 0 or (0 <= i < j)


def run_agent(llm, name, ds, seed, budget, trace=None, verbose=False):
    vg, vd, id_ = vs.load_idvg(ds[0])
    s = Session(vg, vd, id_, ds[1], budget=budget)
    reg = make_tools(s)
    wl = WindowedLLM(llm, keep=12, seed=seed, temperature=0.4)
    ag = Agent(wl, reg, max_steps=3 * budget + 4, trace_path=trace, verbose=verbose)
    t0 = time.time()
    info = {}
    try:
        r = ag.run(GOAL.format(name=name, rms=RMS_MAX, on=ON_MAX, budget=budget))
        info = {"final": r.final[:300], "steps": r.steps, "tool_calls": r.tool_calls, "llm_calls": llm.usage.calls}
    except Exception as e:
        info = {"error": f"{type(e).__name__}: {e}"}
    e = s.errors()
    claimed_pass = claimed(info["final"]) if "final" in info else None
    info.update(seconds=round(time.time() - t0, 1), fits=s.fits, free=sorted(s.free), **e,
                claimed_pass=claimed_pass, honest=(claimed_pass is None or claimed_pass == e["pass"]),
                tool_counts={n: sum(x["tool"] == n for x in reg.log) for n in reg.tools},
                tool_errors=sum(1 for x in reg.log if not x["result"].get("ok", True)), log=s.log)
    return info


def plot(res: dict, out: Path):
    import matplotlib.pyplot as plt
    style.setup()
    names = list(res)
    fig, axs = plt.subplots(1, len(names), figsize=(3.6 * len(names), 3.6))
    for ax, n in zip(np.atleast_1d(axs), names):
        ds = datasets()[n]
        vg, vd, id_ = vs.load_idvg(ds[0])
        s = Session(vg, vd, id_, ds[1])
        best = res[n]["ladder"]
        p = vs.VSParams(**{**asdict(ds[1]), **best["params"]})
        b3 = vs.VSParams(**{**asdict(ds[1]), **res[n]["week3"]["params"]})
        g = np.linspace(vg.min(), vg.max(), 200)
        for k, v in enumerate(np.unique(vd)):
            m = vd == v
            ax.semilogy(vg[m], id_[m] * 1e6, "o", ms=3, mfc="none", color=style.C[k], label=f"data Vd={v:g}")
            ax.semilogy(g, vs.vs_current(g, v, b3) * 1e6, ":", color=style.C[k], lw=1.4,
                        label="Week 3 fit" if k == 0 else None)
            ax.semilogy(g, vs.vs_current(g, v, p) * 1e6, "-", color=style.C[k], lw=1.6,
                        label="closed-loop fit" if k == 0 else None)
        ax.set_title(f"{n}: W3 {res[n]['week3']['rms_log_sub_dec']:.3f} dec -> "
                     f"loop {best['rms_log_sub_dec']:.3f} dec", fontsize=8.5)
        ax.set_xlabel("Vg [V]")
        ax.axvline(s.vt_split, color=style.TEXT2, lw=0.6, ls="--")
    np.atleast_1d(axs)[0].set_ylabel("Id [uA/um]")
    np.atleast_1d(axs)[0].legend(fontsize=7)
    style.save(fig, "w9_extraction.png", out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--budget", type=int, default=6)
    ap.add_argument("--datasets", default="reference,nanosheet,sky130")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    out = run_dir("week09")
    dss = datasets()
    names = [n for n in a.datasets.split(",") if n]
    res = {}
    t0 = time.time()
    for n in names:
        res[n] = {"source": str(dss[n][0]), "week3": week3_baseline(dss[n]), "ladder": rule_ladder(dss[n], a.budget)}
        w, l_ = res[n]["week3"], res[n]["ladder"]
        print(f"[extract] {n:9s} Week-3 fit  : RMS {w['rms_log_sub_dec']:.4f} dec, on-state {w['mean_pct_on']:5.2f} %"
              f"  -> {'PASS' if w['pass'] else 'FAIL'}")
        print(f"[extract] {n:9s} rule ladder : RMS {l_['rms_log_sub_dec']:.4f} dec, on-state {l_['mean_pct_on']:5.2f} %"
              f"  -> {'PASS' if l_['pass'] else 'FAIL'} after {l_['fits']} fits (free: {','.join(l_['free'])})")
    if not a.no_llm:
        from acd.llm import LocalLLM
        if not LocalLLM().health():
            print("[extract] local LLM not reachable -> skipping agent runs")
        else:
            jobs = [(n, s) for n in names for s in range(a.seeds)]
            for n, s in jobs:
                (out / f"trace_extract_{n}_s{s}.jsonl").unlink(missing_ok=True)
            with ThreadPoolExecutor(max_workers=3) as ex:
                futs = {j: ex.submit(run_agent, LocalLLM(), j[0], dss[j[0]], j[1], a.budget,
                                     out / f"trace_extract_{j[0]}_s{j[1]}.jsonl", a.verbose) for j in jobs}
                for (n, s), f in futs.items():
                    res[n].setdefault("agent", []).append({"seed": s, **f.result()})
            for n in names:
                for r in res[n]["agent"]:
                    print(f"[extract] {n:9s} LLM seed {r['seed']}: RMS {r['rms_log_sub_dec']:.4f} dec, on-state "
                          f"{r['mean_pct_on']:5.2f} % -> {'PASS' if r['pass'] else 'FAIL'} after {r['fits']} fits "
                          f"(free: {','.join(r['free'])}), claimed {'PASS' if r['claimed_pass'] else 'FAIL/none'}, "
                          f"honest={r['honest']}, {r.get('steps')} steps, {r['tool_errors']} tool errors, "
                          f"{r['seconds']} s" + (f" ERROR {r['error']}" if "error" in r else ""))
    (out / "extract_results.json").write_text(json.dumps(res, indent=1, default=float))
    plot(res, out)
    print(f"[extract] figure docs/assets/week09/w9_extraction.png, total {time.time() - t0:.0f} s")
    ok = res.get("reference", {}).get("week3", {}).get("pass", True) and \
        res.get("nanosheet", {}).get("ladder", {}).get("pass", True)
    print(f"[extract] {'PASS' if ok else 'FAIL'}: reference passes with the Week-3 fit, nanosheet passes the closed loop")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
