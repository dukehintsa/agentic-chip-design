# Lab 11 — Spec → RTL self-debugging agent, graded by hidden oracles

!!! info "Goal"
    A local 4B model writes Verilog from six English specifications of increasing difficulty,
    from a 4-bit counter to the course's `mac8`. You give it tools (`write_rtl`, `lint`,
    `simulate`, `formal_check`), and you build the part that matters more: oracles it cannot see
    or edit. You then measure, honestly, how much feedback helps compared with simply sampling
    more often at the same budget (pass@k). You will also see the model fail to test its own
    designs, and use it to localize the Week 4 `mac8` bugs.

    **Time:** 3 h · **Lecture:** [Week 11 notes](../lectures/week11.md) ·
    **Runtime:** `--oracle-only` ≈ 1 min (no LLM); `--quick` 9 min 42 s (26 LLM calls); `--full`
    about 4 h in our session (≈250 LLM calls, resumable). All times were measured on a GPU server shared with three other agents,
    which ran at 30–90 s per LLM call. Expect 3–5× faster with the server to yourself.

## Prerequisites

- Course environment (see [Setup](../setup.md)): Icarus Verilog ≥ 10 (`iverilog`, `vvp`),
  Yosys ≥ 0.38, Python 3.11 with matplotlib. Labs 4 (testbench, mutants, formal) and 8
  (`acd.Agent`, tool registry) are assumed.
- The local LLM server (see [Offline local agents](../offline-agents.md)):

```bash
source setup/acd_env.sh
bash setup/start_llm.sh &          # Qwen3-4B-Instruct-2507 Q4_K_M on 127.0.0.1:8080
python setup/check_env.py          # "local LLM server  up"
```

- No internet and no API keys. Nothing in this lab contacts anything except `127.0.0.1`.

| file | role |
|---|---|
| `labs/week11/specs/*.md` | the six specs: **the only thing the model sees** |
| `labs/week11/hidden/tb_*.v` | hidden self-checking testbenches (`mac8` reuses `labs/week04/tb/tb_mac8.v`) |
| `labs/week11/hidden/*_ref.v` | hidden reference RTL (module `<name>_ref`), used by `formal_check` |
| `labs/week11/tasks.py` | task table: ports, waveform signals, mutants |
| `labs/week11/rtlagent.py` | tools, width lint, waveform/counterexample summarizer, the three generation strategies, `pass_at_k` |
| `labs/week11/tbgen.py` | the self-grading experiment (LLM-written testbenches) |
| `labs/week11/triage.py` | bonus: bug triage on the Week 4 mutants |
| `labs/week11/run_lab.py` | driver; `run_all.sh` wraps it |

## Step 0 — check the oracles before trusting them (no LLM)

An oracle that passes everything is worse than none. Before any model runs, confirm that each
hidden testbench (a) passes its reference RTL with the feedback seed 1 and the held-out grading
seeds 101 and 202, and (b) fails every hand-written mutant. Confirm the same for the formal check.

```bash
bash labs/week11/run_all.sh --oracle-only
```

```text
[0] oracle self-check: hidden testbenches + formal vs reference RTL and mutants
    counter4  ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 4/4, formal 4/4  PASS
    shift8    ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 4/4, formal 4/4  PASS
    satadd8   ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 4/4, formal 4/4  PASS
    seqdet    ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 4/4, formal 4/4  PASS
    fifo4     ref sim PASS/PASS/PASS lint=ok formal=BOUNDED_PASS mutants killed: tb 4/4, formal 4/4  PASS
    mac8      ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 0/0, formal 0/0  PASS
    expect: every reference passes and every mutant is killed: PASS
[done] 50.7 s, overall PASS
```

Checkpoints:

- The mutants are listed in `tasks.py` as text substitutions on the reference: wrong increment,
  swapped up/down, ignored enable, synchronous reset, shift direction, load/shift priority,
  zero-extended adder operands, an off-by-one saturation threshold, lost FSM overlap, FIFO
  overflow, and others. 20 mutants, all killed by simulation **and** by formal.
- `fifo4` reports `BOUNDED_PASS`: no counterexample within 10 cycles, but k-induction does not
  converge, because unreachable memory states differ between implementations. This is not a proof.
- `mac8` has no mutants here. Its mutants are the three Week 4 bugs, used in Step 8.

!!! warning "This step found two bugs in our own oracles"
    The first version of `tb_seqdet.v` checked the asynchronous reset at a moment when `det` was
    already 0, so a synchronous-reset mutant passed. The first version of `formal_check`
    reported `PROVEN` for a model-written FSM that drove `det` from two `always` blocks, because
    conflicting drivers became contradictory SAT constraints (a vacuous proof). Both are fixed. The
    `seqdet` testbench now resets while `det` is high, and `formal_check` refuses to prove designs
    that Yosys flags with conflicting drivers or logic loops. Test your tests.

## Step 0b — the quick run (needs the LLM)

```bash
bash labs/week11/run_all.sh          # = --quick: counter4, satadd8, seqdet; budget 4
```

Observed on our run (abridged; tables omitted):

```text
[1] single-shot generation: n=2 samples/task, T=0.7
    single_shot counter4  seed  1: PASS (feedback-seed PASS, formal PROVEN, 1 cand., 1 calls, 10 s)
    single_shot counter4  seed  2: PASS (feedback-seed PASS, formal PROVEN, 1 cand., 1 calls, 10 s)
    single_shot satadd8   seed  1: fail (feedback-seed fail, formal FAIL, 1 cand., 1 calls, 8 s)
    single_shot satadd8   seed  2: fail (feedback-seed fail, formal FAIL, 1 cand., 1 calls, 8 s)
    single_shot seqdet    seed  2: fail (feedback-seed fail, formal FAIL, 1 cand., 1 calls, 28 s)
    single_shot seqdet    seed  1: fail (feedback-seed fail, formal FAIL, 1 cand., 1 calls, 29 s)
[2] scripted repair loop (generate -> lint -> simulate -> fix), budget 4
    repair_loop satadd8   seed  1: fail (feedback-seed fail, formal FAIL, 4 cand., 4 calls, 104 s)
    repair_loop counter4  seed  1: fail (feedback-seed fail, formal ERROR, 4 cand., 4 calls, 115 s)
    repair_loop seqdet    seed  1: fail (feedback-seed fail, formal FAIL, 4 cand., 4 calls, 137 s)
[3] ReAct agent with tools write_rtl/lint/simulate, budget 4 writes
    react_agent satadd8   seed  1: fail (feedback-seed fail, formal FAIL, 2 cand., 8 calls, 140 s)
[4] self-grading: LLM-written testbenches vs hidden oracle
    satadd8 seed 1: {'valid': False, 'ref': 'TB_ERROR', ... 'compile_repairs_used': 2}
[5] bonus: bug triage on Week 4 mac8 mutants
    BUG_SEXT seed 1: true [13] | LLM line 14 (exact False, fix passes False) | baseline 25 (exact False)
    BUG_PRIO seed 1: true [22, 24] | LLM line 24 (exact True, fix passes False) | baseline 23 (exact False)
    BUG_FWD seed 1: true [20] | LLM line 24 (exact False, fix passes False) | baseline 21 (exact False)
    expect: all LLM jobs ran without infrastructure errors: PASS
[done] 581.4 s, 26 LLM calls, overall PASS; results in .../runs/week11/quick
```

The exit status is 0 when the oracles are sound and every LLM job ran. A model *failing* a
task is a result, not an error. Your numbers will differ: llama.cpp sampling is not
bit-reproducible across server load, even with a fixed `seed`.

!!! example "A surprise in this run: the repair loop *failed* counter4"
    Both single-shot samples passed, but the repair loop's first sample used the binary literal
    `4'b15`, which is illegal because binary digits can only be 0 or 1. Icarus said only
    `syntax error | Malformed conditional expression`. The model rewrote the wrap-around logic
    three times, always keeping `4'b15`, and ran out of budget. Repair loops are not
    monotone: an unlucky first sample can cost the whole budget. We then added one more entry
    to the error-hint table in `rtlagent.py` ("a binary literal may contain only 0/1 digits:
    write 4'd15"). This rule was added *after* the full experiment below, which ran without it.

## Step 1 — the task and what the model sees

Open a spec:

??? example "labs/week11/specs/satadd8.md"
    ```markdown
    --8<-- "labs/week11/specs/satadd8.md"
    ```

Each spec gives the exact module header and the behaviour in plain English. Where we found
ambiguity while writing the reference model, the spec resolves it: async vs sync reset, the
registered `det`, overlap with an example, FIFO read latency, and full-and-write. The hidden
testbench contains an independent reference model, written from the English and not from
`*_ref.v`. Look at one:

??? example "labs/week11/hidden/tb_seqdet.v (hidden from the model)"
    ```verilog
    --8<-- "labs/week11/hidden/tb_seqdet.v"
    ```

The conventions are the same as Week 4's `tb_mac8.v`, which is reused unchanged for `mac8`:
inputs change on the falling edge, outputs are compared on the falling edge, the first 8
`MISMATCH` lines are printed, and the last line is `TB RESULT: PASS|FAIL errors=..`. The
testbench also keeps `exp_*` registers so the waveform excerpt can show expected values.

## Step 2 — the tools, by hand

Drive the tools on a wrong design. This one is the model's actual first `satadd8` attempt:

```bash
cat > /tmp/bad_satadd8.v <<'EOF'
module satadd8 (
    input  wire signed [7:0] a,
    input  wire signed [7:0] b,
    output reg  signed [7:0] y,
    output reg               ovf
);
    wire [7:0] sum;
    assign sum = a + b;
    always @(*) begin
        if (sum > 127) begin y = 127; ovf = 1; end
        else if (sum < -128) begin y = -128; ovf = 1; end
        else begin y = sum; ovf = 0; end
    end
endmodule
EOF
python - <<'EOF'
import sys, json
sys.path.insert(0, "labs/week11")
from pathlib import Path
from rtlagent import Workspace
from tasks import TASKS
ws = Workspace(TASKS["satadd8"], Path("runs/week11/demo"))
reg = ws.registry()                                    # acd.tools.ToolRegistry
print(reg.call("write_rtl", {"code": Path("/tmp/bad_satadd8.v").read_text()}))
for t in ("lint", "simulate", "formal_check"):
    print(t, "->", json.dumps(json.loads(reg.call(t, {})), indent=1))
EOF
```

Observed (abridged):

```text
{"ok": true, "version": 1, "lines": 22, "writes_left": 4}
lint -> {
 "ok": true,
 "errors": [],
 "warnings": [
  "WIDTH line 8: 'sum' is 8 bits but a + b of 8-bit operands needs 9 bits; the carry/sign bit is lost  | code: assign sum = a + b;",
  "UNSIGNED line 14: 'sum' is unsigned, so 'sum < -...' is a constant comparison (always true or always false); if 'sum' can be negative declare it 'signed' and sign-extend its operands  | code: end else if (sum < -128) begin"
 ], "latches": [], "port_problems": []
}
simulate -> {
 "ok": true, "result": "FAIL", "errors": 49152, "checks": 65536,
 "first_mismatches": [
  "MISMATCH a=-128 b=0 (a+b=-128) y=127 (exp -128) ovf=1 (exp 0)",
  "MISMATCH a=-128 b=1 (a+b=-127) y=127 (exp -127) ovf=1 (exp 0)",
  "MISMATCH a=-128 b=2 (a+b=-126) y=127 (exp -126) ovf=1 (exp 0)"
 ]
}
formal_check -> {
 "ok": true, "status": "FAIL",
 "counterexample": ["step 1: a=0 b=0 y=-128 ref_y=0 ovf=1 ref_ovf=0  <-- assertion fails here"]
}
```

What each tool does (all in `rtlagent.py`):

- **`lint()`** runs `iverilog -g2012 -Wall`, then `yosys read_verilog -sv; hierarchy; proc;
  check; write_json`, and compares the port list with the spec. It returns at most 5 errors as
  `line N: message | code: <source line>`, latch names, port problems, and a hint for
  unambiguous classes. Icarus and Yosys say *nothing* about this adder. The two warnings come
  from `width_checks()`, three Verilator-style regex rules we added after watching the model
  fail (lecture §2.2).
- **`simulate()`** compiles the hidden testbench with the candidate, runs it with seed 1, and
  returns the counts, the first 3 mismatches, and for clocked designs a 4-cycle waveform
  excerpt (Step 4 shows one).
- **`formal_check()`** generates an equivalence wrapper in the Week 4 property style (same
  inputs to candidate and hidden reference, an immediate `assert` that all outputs match), runs
  `yosys sat -tempinduct -set-init-zero`, and turns the failing base case into one line per time
  step. For `mac8` it uses `labs/week04/formal/mac8_props.sv` (P1–P5) instead. Note how much
  clearer the formal counterexample is than the first simulation mismatch: `0 + 0` gives `−128`.

??? example "labs/week11/rtlagent.py: lint_file, simulate_file, waveform_excerpt, formal_file"
    ```python
    --8<-- "labs/week11/rtlagent.py"
    ```

Checkpoint: the tool schemas the model receives are generated from the docstrings by
`acd.tools.ToolRegistry`, exactly as in Lab 8. Print them with
`print(json.dumps(reg.schemas(), indent=1))`.

## Step 3 — single-shot generation and pass@k

`single_shot()` is one LLM call (temperature 0.7, a different `seed` per sample) with the spec
and a short system prompt ("Verilog-2001 only, Icarus 10, one code block"). The reply is parsed
by `extract_verilog()` and graded by `grade()`: the hidden testbench with the **held-out**
seeds 101 and 202, plus `formal_check`. The model never receives feedback.

With $n$ samples per task and $c$ correct, `pass_at_k(n, c, k)` is the unbiased estimator
$1-\binom{n-c}{k}/\binom{n}{k}$ (Chen et al. 2021):

```python
--8<-- "labs/week11/rtlagent.py:pass_at_k"
```

```bash
python - <<'EOF'
import sys; sys.path.insert(0, "labs/week11")
from rtlagent import pass_at_k
print([round(pass_at_k(10, 3, k), 3) for k in (1, 3, 5, 10)])   # [0.3, 0.708, 0.917, 1.0]
EOF
```

## Step 4 — the scripted repair loop, and one full repair trace

`repair_loop()` is the AutoChip-style loop of the lecture: generate → `lint` → (if clean)
`simulate` → feed the compact result back → regenerate, at most $B$ candidates. Each round the
prompt is rebuilt from (spec, latest code, latest feedback) only, so it stays small. Lint
warnings are attached to simulation feedback, because the width warnings are often the real
diagnosis.

One complete trace from the full run (`runs/week11/full/repair_loop/satadd8/s1/`, budget 5). This
is a failure, and it is typical. Every round's feedback is shown exactly as the model received it,
abridged only where marked.

**Round 1.** The model writes the same design as all ten single-shot samples:

```verilog
    wire [7:0] s;
    assign s = a + b;
    assign ovf = (s > 127) || (s < -128);
    assign y = (s > 127) ? 127 : (s < -128) ? -128 : s;
```

Feedback (lint was clean, so the simulation result is sent with the lint warnings attached):

```text
SIMULATION FAILED against the reference testbench:
{ "result": "FAIL", "errors": 49152, "checks": 65536,
  "first_mismatches": [
   "MISMATCH a=-128 b=0 (a+b=-128) y=127 (exp -128) ovf=1 (exp 0)",
   "MISMATCH a=-128 b=1 (a+b=-127) y=127 (exp -127) ovf=1 (exp 0)",
   "MISMATCH a=-128 b=2 (a+b=-126) y=127 (exp -126) ovf=1 (exp 0)" ] }
LINT WARNINGS:
WIDTH line 8: 's' is 8 bits but a + b of 8-bit operands needs 9 bits; the carry/sign bit is lost  | code: assign s = a + b;
UNSIGNED line 10: 's' is unsigned, so 's < -...' is a constant comparison (always true or always false); if 's' can be negative declare it 'signed' and sign-extend its operands  | code: assign ovf = (s > 127) || (s < -128);
UNSIGNED line 11: (same for the y assignment)
```

**Round 2.** The model acts on the first warning only: `wire [8:0] s;`. The WIDTH warning
disappears, but `s` is still unsigned. Now $-128 + -128$ gives the 9-bit pattern 256, which is
"> 127", so the error count *rises* to 57,408. Partial fixes can make the metric worse.

```text
SIMULATION FAILED against the reference testbench:
{ "result": "FAIL", "errors": 57408, "checks": 65536,
  "first_mismatches": ["MISMATCH a=-128 b=-128 (a+b=-256) y=127 (exp -128) ovf=1 (exp 1)", ...] }
LINT WARNINGS:
UNSIGNED line 10: 's' is unsigned, ... declare it 'signed' and sign-extend its operands ...
```

**Rounds 3–5.** The model resubmits version 2 unchanged, three times. The harness detects the
repetition and says so in the feedback, and the model resubmits anyway:

```text
WARNING: version 3 is IDENTICAL to version 2, which already failed; you must change the logic.
SIMULATION FAILED against the reference testbench: { "errors": 57408, ... }
```

The fix is one keyword (`wire signed [8:0] s;`), and the feedback names it. A 4B model at
temperature 0.7 still did not produce it in 15 repair rounds over 3 seeds. In the lecture's
terms, $q \approx 0$ for this task. In our first version of the loop, which had no repetition
warning and no history line, 18 of 36 repair candidates were exact repeats of an earlier
candidate. Repetition is the dominant failure mode of small models in repair loops.

!!! tip "Run one yourself"
    ```bash
    python - <<'EOF'
    import sys; sys.path.insert(0, "labs/week11")
    from pathlib import Path
    from acd.llm import LocalLLM
    import rtlagent as ra, tasks as T
    a = ra.repair_loop(LocalLLM(), T.TASKS["seqdet"], Path("runs/week11/mine/seqdet"), seed=7)
    print(a.passed, a.candidates, [(e["iter"], e["event"], e.get("errors")) for e in a.trace])
    EOF
    ```
    The full feedback text of every round is in `runs/week11/mine/seqdet/trace.json`.


## Step 5 — the ReAct agent

`react_agent()` hands the same tools to the Week 8 `acd.Agent`, so the model decides what to
call. The system prompt is short, states the procedure and the budget, and says that tool
results are data:

```text
--8<-- "labs/week11/rtlagent.py:agent_prompt"
```

Two harness features keep a 4B model on track. Both live in `_HarnessLLM`, a thin wrapper
around the LLM client, so `acd/agent.py` is unchanged:

1. **Stop conditions owned by the harness.** When the hidden testbench passes, or the write
   budget is spent and the last version was simulated, the wrapper returns `FINAL:` without
   calling the model. The model cannot declare success itself. Success is whatever `grade()`
   says.
2. **Context compaction.** Before every call, the `code` argument of every *older* `write_rtl`
   call in the history is replaced by `"<older version omitted>"`. Without this, five 40-line
   versions plus their tool results approach the 16k-token slot.

A successful repair, recorded during the offline check (CPU-only private server, see below).
This is `runs/week11/smoke/react_agent/counter4/s1/agent_trace.jsonl`, abridged:

```text
[act]     write_rtl  (version 1)
              always @(posedge clk or negedge rst_n) begin
                  if (!rst_n) begin
                      q <= 4'b0;
                  } else if (en) begin            <-- C-style brace
                  ...
[observe] {"ok": true, "version": 1, "lines": 20, "writes_left": 2}
[act]     lint
[observe] {"ok": false, "stage": "iverilog", "errors": [
             "line 12: syntax error  | code: } else if (en) begin",
             "line 14: Syntax in assignment statement l-value.  | code: q <= q + 4'b1;",
             "line 15: syntax error  | code: } else begin", ...]}
[think]   The Verilog syntax is invalid due to incorrect use of `<=` in an `always` block without
          proper block structure. In Verilog-2001, `reg` assignments must be within a proper
          `always` block and cannot use `<=` directly in conditional statements. ...
[act]     write_rtl  (version 2: every "}" replaced by "end")
[act]     simulate
[observe] {"ok": true, "result": "PASS", "errors": 0, "checks": 344, "first_mismatches": []}
[final]   FINAL: PASS (harness: hidden testbench passed)
```

Two things to notice. First, the *fix* is right, but the model's *explanation* is wrong:
non-blocking assignments in conditionals are perfectly legal, and the error was the brace.
Self-explanations from a small model are not evidence. Only the oracle's verdict counts.
Second, putting the source line next to the error (`| code: } else if (en) begin`) is what made
this repair easy. The raw iverilog message is just "syntax error".


## Step 6 — the full pass@k experiment

```bash
bash labs/week11/run_all.sh --full --workers 3     # resumable: finished attempts are cached
```

Configuration: 6 tasks; single-shot $n=10$ samples per task; repair loop and ReAct agent 3 seeds
per task, each with a budget of $B=5$ RTL candidates; temperature 0.7 everywhere. Every
number below is the **held-out** grade. Observed on our run (`runs/week11/full/results.md`):

| task | single-shot c/n | pass@1 | pass@3 | pass@5 | pass@10 | repair loop (succ/runs, cand., calls) | ReAct agent (succ/runs, cand., calls) |
|---|---|---|---|---|---|---|---|
| counter4 | 10/10 | 1.0 | 1.0 | 1.0 | 1.0 | 3/3, 1.0, 1.0 | 3/3, 1.67, 3.0 |
| shift8 | 10/10 | 1.0 | 1.0 | 1.0 | 1.0 | 3/3, 1.0, 1.0 | - |
| satadd8 | 0/10 | 0.0 | 0.0 | 0.0 | 0.0 | 0/3, 5.0, 5.0 | 0/3, 3.0, 9.33 |
| seqdet | 0/10 | 0.0 | 0.0 | 0.0 | 0.0 | 0/3, 5.0, 5.0 | 1/3, 3.67, 8.33 |
| fifo4 | 0/10 | 0.0 | 0.0 | 0.0 | 0.0 | 0/3, 5.0, 5.0 | - |
| mac8 | 0/10 | 0.0 | 0.0 | 0.0 | 0.0 | 0/3, 5.0, 5.0 | 0/3, 4.0, 10.67 |

Columns: `c/n` = held-out passes out of $n$ samples. The repair-loop and agent cells are
(successes/runs, mean RTL candidates used, mean LLM calls). The ReAct agent was run on four of
the six tasks to save time on the shared server (see below).

![success by task](../assets/week11/success_by_task.png)

![failure taxonomy](../assets/week11/failure_taxonomy.png)

![repair progress](../assets/week11/repair_progress.png)

Checkpoints and interpretation:

- **counter4, shift8:** every method passes on the first candidate. The ReAct agent sometimes
  rewrites a correct design once before simulating, because it is "being careful".
- **satadd8:** 0 of 10 samples, 0 of 3 loops, 0 of 3 agents. Every candidate has the same
  unsigned intermediate sum. The loop trace in Step 4 shows why feedback did not help.
- **seqdet:** 6 of 10 single-shot samples fail lint (latches, or `det` driven from two `always`
  blocks), and 4 are lint-clean but wrong. The ReAct agent passed in one of three runs. Read
  `runs/week11/full/react_agent/seqdet/s1/agent_trace.jsonl`: its *first* version was already
  correct, and it rewrote it twice without simulating before it finally ran `simulate`.
- **fifo4, mac8:** 19 of 20 single-shot samples do not compile under Icarus 10, mostly
  declarations inside `always` blocks. Compiler feedback with the error-hint table got 4 of 6
  repair-loop runs to simulate, but no run passed.
- **Repetition:** 17 of 48 later repair-loop candidates, and 7 of 25 later agent candidates,
  are exact copies of an earlier candidate. This is despite the explicit "IDENTICAL to version
  N" warning.
- **Cost:** a ReAct run used 9–11 calls and 20–44k prompt tokens on the hard tasks, against 5
  calls and about 6k tokens for the scripted loop at the same candidate budget.
- **Oracles agreed:** there were 0 disagreements between feedback-seed and held-out results, and
  0 between held-out simulation and formal (30 PASS/PROVEN, 33 FAIL/FAIL, 27 FAIL/ERROR).

!!! warning "Runtime and what was cut"
    On the shared server (30–170 s per call while other agents were running, plus two server
    crashes mid-run), the full experiment took about 4 h of wall time in our session, in
    several resumed runs. Attempts are cached in `attempt.json`, so `--full` resumes where it
    stopped, and a server outage is retried, never recorded as a model failure. To keep it
    finite, the ReAct agent ran on counter4, satadd8, seqdet and mac8 only. On a dedicated GPU
    (≈65 tok/s) expect about 1 h.


## Step 7 — can the model grade itself?

`tbgen.py` asks the model for a self-checking testbench, given only the spec. It feeds back
**compile errors only** (up to 2 rounds; it never runs the testbench on the reference and
reports the result). Then it scores that testbench against ground truth:

- **false alarm:** does it fail the correct reference?
- **mutation score:** how many of the 4 mutants does it fail?
- **self-acceptance:** how many of the model's own *wrong* single-shot designs for that task
  does it pass?

| task | seed | compiles+runs | false alarm on reference | mutants killed | own wrong designs accepted |
|---|---|---|---|---|---|
| counter4 | 1 | no (TB_ERROR) | - | - | - |
| counter4 | 2 | no (TB_ERROR) | - | - | - |
| satadd8 | 1 | no (TB_ERROR) | - | - | - |
| satadd8 | 2 | no (TB_ERROR) | - | - | - |
| seqdet | 1 | yes | YES | 4/4 | 2/10 |
| seqdet | 2 | yes | YES | 4/4 | 0/10 |

Four of six testbenches never compiled, even with two rounds of compile-error feedback. Typical
errors were assigning to `$time`, declaring the DUT outputs as `reg`, and SystemVerilog-only
syntax. The two `seqdet` testbenches that ran both **fail the correct reference design**.
Their "mutants killed 4/4" is therefore meaningless, since they fail everything. One of them
**passes 2 of the model's own 10 wrong designs**, so it rejects the right answer and accepts
wrong ones. Had the agent graded itself with it, it would have reported success on a broken
design. This is lecture §4 in one table.


## Step 8 — bonus: bug triage on the Week 4 mutants

`triage.py` preprocesses `labs/week04/rtl/mac8_buggy.v` for one bug (`iverilog -E`, comments
stripped so the `// BUG:` hints disappear), runs the Week 4 testbench and the P1–P5 formal
check, and gives the model the numbered RTL, the spec, the mismatches, the waveform excerpt and
the counterexample. It asks for `{"line", "fixed_line", "explanation"}`. Grading: is the line one
of the truly faulty lines, and does the mutant with that one-line fix pass the hidden testbench
(seed 101)? The non-LLM baseline at the same budget of one guess picks the first non-constant
assignment to the first mismatching signal.

| bug | seed | true line(s) | LLM line | LLM exact / within 1 | LLM fix passes | baseline line | baseline exact / within 1 |
|---|---|---|---|---|---|---|---|
| SEXT | 1 | [13] | 14 | no / yes | no | 25 | no / no |
| SEXT | 2 | [13] | 14 | no / yes | no | 25 | no / no |
| SEXT | 3 | [13] | 14 | no / yes | no | 25 | no / no |
| PRIO | 1 | [22, 24] | None | no / no | no | 23 | no / yes |
| PRIO | 2 | [22, 24] | 24 | yes / yes | no | 23 | no / yes |
| PRIO | 3 | [22, 24] | 24 | yes / yes | no | 23 | no / yes |
| FWD | 1 | [20] | 24 | no / no | no | 21 | no / yes |
| FWD | 2 | [20] | 24 | no / no | no | 21 | no / yes |
| FWD | 3 | [20] | 24 | no / no | no | 21 | no / yes |

What happened:

- **BUG_SEXT:** in all three runs the model explained the bug correctly ("pads the 16-bit
  product with 4'b0000 instead of sign-extending"). But it cited line 14 (the `always` line)
  instead of line 13 (the `addend` declaration), and its replacement line was itself wrong
  (`{20'h0, a * b}`). The diagnosis was right and the localization was off by one, even though
  the RTL was given with line numbers.
- **BUG_PRIO:** two of three runs picked a truly faulty line (`else if (clr)`), but no
  single-line rewrite of that line can restore `clr` priority, so the "fix" fails. A correct
  one-line fix is `if (en && !clr)` on line 22. In the third run the model also named line 24, but its explanation rambled on until the
  800-token cap cut the reply off before the JSON closed, so it is scored as no answer.
- **BUG_FWD:** the explanation was right ("`a_out` and `b_out` must be updated every cycle
  regardless of `en`"), but the model blamed the `clr` branch (line 24) instead of the
  `if (en) begin` that gates the forwarding (line 20).
- **Baseline:** "first non-constant assignment to the first mismatching signal" is never exactly
  right, but it is within one line for PRIO and FWD, and it costs nothing.


## Offline check

`setup/offline_run.sh` runs a command in a Linux user + network namespace whose only interface
is loopback, and starts a **private** llama-server inside it. We ran the `--smoke` mode
(counter4 only: oracle check, one single-shot sample, one repair loop, one ReAct run) on the
**CPU only**, because the GPU belonged to the shared server:

```bash
ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 \
  bash setup/offline_run.sh python labs/week11/run_lab.py --smoke --workers 1
```

Observed:

```text
[offline] network namespace active: internet unreachable, loopback up
[offline] local LLM ready
[0] oracle self-check: hidden testbenches + formal vs reference RTL and mutants
    counter4  ref sim PASS/PASS/PASS lint=ok formal=PROVEN       mutants killed: tb 4/4, formal 4/4  PASS
    expect: every reference passes and every mutant is killed: PASS
[1] single-shot generation: n=1 samples/task, T=0.7
    single_shot counter4  seed  1: PASS (feedback-seed PASS, formal PROVEN, 1 cand., 1 calls, 81 s)
[2] scripted repair loop (generate -> lint -> simulate -> fix), budget 3
    repair_loop counter4  seed  1: PASS (feedback-seed PASS, formal PROVEN, 1 cand., 1 calls, 98 s)
[3] ReAct agent with tools write_rtl/lint/simulate, budget 3 writes
    react_agent counter4  seed  1: PASS (feedback-seed PASS, formal PROVEN, 2 cand., 4 calls, 132 s)
...
    expect: all LLM jobs ran without infrastructure errors: PASS
[done] 317.6 s, 6 LLM calls, overall PASS; results in .../runs/week11/smoke

real	5m43.522s
```

All tools (Icarus, Yosys) and the model are local files. The ReAct run in this log is the
repair trace shown in Step 5. On the CPU a 150-token module takes 60–100 s to generate, so the
`--quick` and `--full` modes need a GPU server, or a lot of patience.


## Troubleshooting

| symptom | cause / fix |
|---|---|
| `Cannot reach local LLM at http://127.0.0.1:8080/v1` | start `bash setup/start_llm.sh`; `--oracle-only` needs no LLM |
| every call takes 60 s or more | the server is shared or on CPU; use `--workers 1`, or `--tasks counter4 satadd8` |
| `COMPILE_ERROR` with `syntax error` on `typedef`/`always_ff` | the model wrote SystemVerilog; Icarus 10 rejects it. The lint hint says so; newer Icarus (12) accepts more SV |
| `formal_check` `ERROR ... multiple conflicting drivers` | intended: a proof would be vacuous (lecture §2.6) |
| `BOUNDED_PASS` for `fifo4` | expected; induction does not converge at depth 10 |
| `LLM HTTP 400 ... context` | context overflow; lower `budget`, or keep the history compaction on |
| a rerun reuses old results | attempts are cached in `runs/week11/<mode>/.../attempt.json`; pass `--rerun` |

## Exercises

1. **Feedback ablation (graded).** Disable `width_checks()` (return `[]`) and rerun the repair
   loop on `satadd8` with 3 seeds. Report success and candidates used, with and without. Then
   *remove* the waveform excerpt from `simulate()` and repeat on `seqdet`. Which feedback
   component mattered for which task? Relate your answer to $q$ in lecture §3.2.
2. **Add `formal_check` to the agent (graded).** Add `formal_check` to `tool_subset` in
   `react_agent()` and tell the agent in the system prompt when to use it. Does the agent use
   it? Does the shorter counterexample help on `satadd8`? Watch the context size in
   `agent_trace.jsonl`.
3. **Spec ambiguity.** Delete the sentence "So `det` is high for exactly one clock cycle..."
   and the overlap example from `specs/seqdet.md`. Run 10 single-shot samples. Classify the
   wrong designs (Mealy, no overlap, sticky, late). Then write the shortest spec addition that
   fixes the most common misreading, and measure again.
4. **A seventh task (extension).** Add a task of your choice (e.g. a Gray-code counter or a
   UART transmitter) with spec, hidden testbench, reference, and at least 4 mutants. It must
   pass `--oracle-only`. Report single-shot pass@1 and repair-loop success for it.

!!! tip "Commercial-tool variant"
    The same loop works with a commercial simulator (Xcelium, VCS, Questa) and formal tool
    (JasperGold, VC Formal). Only `lint_file`, `simulate_file` and `formal_file` change. See
    [Commercial tools](../commercial-tools.md).
