#!/usr/bin/env python3
"""eda_tool.py -- wrap a batch-mode commercial EDA run as an agent tool (Week 8+ commercial variant).

Course: Agentic Chip Design, labs/commercial/week08_wrap. Standard library only (runs with the
department server's system python3 as well as the course environment).

Ideas shown (see docs/commercial-tools.md, "Wrapping commercial tools as agent tools"):
  * batch-only invocation, hard timeout, own working directory per call;
  * license-aware concurrency: a per-feature counting lock (flock on N slot files) so that several
    agents/students on one server never hold more than N seats of e.g. "hspice" at once;
  * classification of failures into LICENSE_UNAVAILABLE / TIMEOUT / TOOL_ERROR / OK, so the agent
    can tell "retry later" from "your design/deck is wrong";
  * compact structured JSON observations (a small local LLM cannot read a 2 MB .lis file).

Example (CLI):
  python3 eda_tool.py --feature hspice --slots 2 --cwd /tmp/w3 -- hspice inv_sky130.sp -o inv
In an `acd` ToolRegistry you would register `run_eda(...)` behind narrower tools such as
`simulate_inverter(wn, wp)` that also parse the result (see week03_hspice/parse_hspice.py).
"""
import argparse, fcntl, json, os, re, subprocess, sys, time

# Phrases seen in license-checkout failures (FlexNet / Cadence / Synopsys / Siemens wording).
LICENSE_PATTERNS = [
    r"Unable to checkout a license", r"License checkout failed", r"Cannot connect to license server",
    r"No such feature exists", r"Licensed number of users already reached", r"license.*expired",
    r"FLEXnet Licensing error", r"Invalid license environment", r"Failed to obtain license",
    r"\*E,.*LICENSE", r"lic.*denied",
]
# Some tools print a harmless "feature X expired" for one feature and fall back to another
# (we saw this with Sentaurus sde/sdevice), so "expired" alone is only fatal if the run also failed.
ERROR_PATTERNS = [r"\*\*error\*\*", r"^Error[:\s]", r"\*E,", r"\*F,", r"^\*\* Error", r"ERROR:"]


class SeatLock:
    """Counting lock: hold one of `slots` lock files in `dirpath` for `feature` (blocks up to `wait` s)."""

    def __init__(self, feature, slots, dirpath=None, wait=600):
        self.dir = dirpath or os.path.join(os.environ.get("TMPDIR", "/tmp"), "acd_seats_" + os.environ.get("USER", "u"))
        self.feature, self.slots, self.wait, self.fh = feature, max(1, slots), wait, None

    def __enter__(self):
        os.makedirs(self.dir, exist_ok=True)
        t0 = time.time()
        while True:
            for k in range(self.slots):
                fh = open(os.path.join(self.dir, "%s.%d.lock" % (self.feature, k)), "w")
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.fh = fh
                    return self
                except BlockingIOError:
                    fh.close()
            if time.time() - t0 > self.wait:
                raise TimeoutError("no free %s seat after %d s" % (self.feature, self.wait))
            time.sleep(2)

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN); self.fh.close()


def classify(rc, text, timed_out):
    lic = [l for l in text.splitlines() if any(re.search(p, l, re.I) for p in LICENSE_PATTERNS)]
    err = [l for l in text.splitlines() if any(re.search(p, l) for p in ERROR_PATTERNS) and l not in lic]
    if timed_out:
        return "TIMEOUT", err[:5]
    if rc != 0 and lic:
        return "LICENSE_UNAVAILABLE", lic[:5]
    if rc != 0 or err:
        return "TOOL_ERROR", (err or text.strip().splitlines()[-5:])[:5]
    return "OK", lic[:3]          # rc==0: any license lines are warnings (e.g. fallback feature)


def run_eda(cmd, cwd, feature, slots=1, timeout=900, log_tail=20):
    """Run `cmd` (list) in `cwd` under a seat lock; return a compact JSON-able dict."""
    os.makedirs(cwd, exist_ok=True)
    t0 = time.time()
    with SeatLock(feature, slots):
        try:
            p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=timeout, universal_newlines=True)
            rc, out, to = p.returncode, p.stdout, False
        except subprocess.TimeoutExpired as e:   # the child is killed -> its license is released
            rc, out, to = -1, (e.output or b"").decode(errors="replace") if isinstance(e.output, bytes) else (e.output or ""), True
        except FileNotFoundError:
            return {"status": "TOOL_ERROR", "detail": ["executable not found: %s (did you source env.sh?)" % cmd[0]]}
    with open(os.path.join(cwd, "tool.log"), "w") as f:
        f.write(out)
    status, detail = classify(rc, out, to)
    return {"status": status, "rc": rc, "seconds": round(time.time() - t0, 1), "detail": detail,
            "log": os.path.join(cwd, "tool.log"), "tail": out.strip().splitlines()[-log_tail:] if status != "OK" else []}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--feature", required=True, help="license feature / tool name used for the seat lock")
    ap.add_argument("--slots", type=int, default=1, help="max concurrent seats this user may hold")
    ap.add_argument("--cwd", required=True)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    r = run_eda(cmd, a.cwd, a.feature, a.slots, a.timeout, log_tail=5)
    print(json.dumps(r))
    return 0 if r["status"] == "OK" else 2


if __name__ == "__main__":
    sys.exit(main())
