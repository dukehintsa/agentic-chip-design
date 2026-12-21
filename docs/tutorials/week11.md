# Lab 11 — Spec → RTL self-debugging agent, graded by hidden oracles

!!! info "Goal"
    A local 4B model writes Verilog from six English specifications of increasing difficulty,
    from a 4-bit counter to the course's `mac8`. You give it tools (`write_rtl`, `lint`,
    `simulate`, `formal_check`), and you build the part that matters more: oracles it cannot see
    or edit. You then measure, honestly, how much feedback helps compared with simply sampling
    more often at the same budget (pass@k). You will also see the model fail to test its own
    designs, and use it to localize the Week 4 `mac8` bugs.

    **Time:** 3 h · **Lecture:** [Week 11 notes](../lectures/week11.md) ·
    **Runtime:** `--oracle-only` ≈ 1 min (no LLM); `--quick` __QUICK_RUNTIME__; `--full`
    __FULL_RUNTIME__. All times were measured on a GPU server shared with three other agents,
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

__REPAIR_TRACE__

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

__REACT_TRACE__

## Step 6 — the full pass@k experiment

```bash
bash labs/week11/run_all.sh --full --workers 3     # resumable: finished attempts are cached
```

Configuration: 6 tasks; single-shot $n=10$ samples per task; repair loop and ReAct agent 3 seeds
per task, each with a budget of $B=5$ RTL candidates; temperature 0.7 everywhere. Every
number below is the **held-out** grade. Observed on our run (`runs/week11/full/results.md`):

__FULL_TABLE__

![success by task](../assets/week11/success_by_task.png)

![pass@k curves](../assets/week11/passk_curves.png)

![repair progress](../assets/week11/repair_progress.png)

__FULL_DISCUSSION__

## Step 7 — can the model grade itself?

`tbgen.py` asks the model for a self-checking testbench, given only the spec. It feeds back
**compile errors only** (up to 2 rounds; it never runs the testbench on the reference and
reports the result). Then it scores that testbench against ground truth:

- **false alarm:** does it fail the correct reference?
- **mutation score:** how many of the 4 mutants does it fail?
- **self-acceptance:** how many of the model's own *wrong* single-shot designs for that task
  does it pass?

__TBGEN__

## Step 8 — bonus: bug triage on the Week 4 mutants

`triage.py` preprocesses `labs/week04/rtl/mac8_buggy.v` for one bug (`iverilog -E`, comments
stripped so the `// BUG:` hints disappear), runs the Week 4 testbench and the P1–P5 formal
check, and gives the model the numbered RTL, the spec, the mismatches, the waveform excerpt and
the counterexample. It asks for `{"line", "fixed_line", "explanation"}`. Grading: is the line one
of the truly faulty lines, and does the mutant with that one-line fix pass the hidden testbench
(seed 101)? The non-LLM baseline at the same budget of one guess picks the first non-constant
assignment to the first mismatching signal.

__TRIAGE__

## Offline check

__OFFLINE__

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
