# Week 11 — Agentic front-end: spec → RTL → verification

Agentic Chip Design: Atoms to Systems

Part 2 · design thread: `mac8` regenerated from an English spec

Note: This week a local 4B model writes RTL from English. Most of the lecture is about the machinery that decides whether to believe it. Every number on these slides comes from the lab run on Qwen3-4B-Instruct.

---

## Learning objectives

- Classify how LLM-written RTL fails, and which tool catches each class
- Build a generate → lint → simulate → repair loop with compact feedback
- Keep the oracle independent: hidden testbench, held-out seeds, formal
- Compress a VCD or a counterexample into a few hundred tokens
- Compute pass@k correctly; read VerilogEval / RTLLM critically
- Spot and remove spec ambiguity

---

## Generation is cheap, belief is expensive

- A 40-line module: 15–60 s on our shared local server
- Verification was already ~half of ASIC effort (Week 4)
- Fluent wrong code beats code review by eye
- Same model writes design and test → **correlated errors**

Note: If generation is free, you generate many candidates, and every one needs a verdict. That is why this lecture is mostly about oracles.

---

## Failure taxonomy (all seen in the lab)

| class | example | caught by |
|---|---|---|
| dialect | `typedef enum`, `always_ff` on Icarus 10 | iverilog |
| width / sign | `wire [7:0] sum = a + b` | our width lint, sim |
| latch | incomplete `always @*` | yosys `proc` |
| multiple drivers | `det` in two always blocks | yosys `check` |
| spec misread | sync reset, lost overlap, sticky output | hidden TB only |

Note: Only the last row needs knowledge of the intent. Everything above it is a tool problem and should never reach the simulator.

---

## Width and sign: the model's satadd8

```verilog
wire [7:0] sum;            // unsigned, 8 bits
assign sum = a + b;        // carry/sign lost
if (sum > 127) ...         // MSB set -> "overflow"
else if (sum < -128) ...   // -128 -> 2^32-128: always true
```

- $a,b \in [-128,127] \Rightarrow a+b \in [-256, 254]$: needs **9 bits**
- Any unsigned operand → whole expression unsigned
- Output is always +127 or −128: 49,152 / 65,536 pairs wrong
- Formal cex: `a=0 b=0 y=-128 ref_y=0`

Note: The unsized literal -128 is a 32-bit signed integer, but the comparison is unsigned because sum is unsigned, so it becomes 2^32-128. Neither iverilog -Wall nor yosys check warns about either line. Verilator would. We added three regex checks so the agent can see the problem.

---

## Fix: `wire signed [8:0] s = a + b;`

- Signed operands + 9-bit signed target → automatic sign extension
- Model's 2nd attempt: `{1'b0, a} + {1'b0, b}` → zero-extends
- Concatenation is **always unsigned**
- Lesson: **an agent can only fix what its tools make visible**

Note: The ZEXT rule in width_checks exists because of the model's second attempt.

---

## Latches, blocking, synthesizability

```verilog
always @* if (sel) y = a;                  // latch
always @(posedge clk) begin
  q1 = d; q2 = q1; end                     // one flop, not two
```

- Non-blocking for sequential, blocking for combinational (Cummings 2000)
- `#delay`, `initial`, `real`, unbounded `while`: simulate, don't synthesize
- Lint = iverilog **and** `yosys read_verilog; proc; check`

---

## Multiple drivers make formal vacuous

- Model wrote `det <= 0` in one always block, `det <= 1` in another
- Icarus: last writer wins
- Yosys: "multiple conflicting drivers"
- In SAT: contradictory constraints → `PROVEN` for a wrong design
- Our `formal_check` now refuses to report a proof in this case

Note: This happened in the first version of our lab. A proof is only as good as its constraints.

---

## The repair loop

```text
spec → GENERATE → LINT ─fail→ feedback ─┐
          ▲         │ok                 │
          │         ▼                   │
          │     SIMULATE (hidden) ─fail─┤
          │         │pass               │
          └── budget B left? ◄──────────┘
```

- Equal budget: $B = 5$ RTL candidates for every strategy
- Scripted loop (context rebuilt each round) vs ReAct agent (Week 8 `Agent`)

Note: AutoChip and RTLFixer are published versions of this loop. Self-debugging (Chen et al. 2023) is the software precedent.

---

## When does feedback help?

$$P_\text{sample}(k) = 1-(1-p)^k$$

$$P_\text{repair}(k) = 1-(1-p)(1-q)^{k-1}$$

- $p$: chance a fresh sample is right; $q$: chance feedback fixes a wrong one
- Feedback wins iff $q > p$
- Systematic misconception: $p\approx 0$; only feedback that *exposes* it raises $q$

---

## Compiler feedback for a 4B model

```json
{"ok": false, "stage": "iverilog",
 "errors": ["line 4: syntax error | code: assign sum = a + b"],
 "hint": "..."}
```

- First ≤ 5 errors; line number **plus** the source line
- Strip paths and banners; separate stages
- Hints only for unambiguous classes (latch, ports, SV keywords, drivers)
- Interface check against the spec's port table

---

## Never let the generator grade itself

- Same model, same misreading → test encodes the same wrong behaviour
- $P(\text{test misses} \mid \text{design wrong}) \to 1$ for exactly the bugs that matter
- An agent can also weaken, delete or special-case a test it can edit
- "All tests pass" from its own testbench = self-consistency, not correctness

---

## Independent oracles in the lab

| oracle | what it prevents |
|---|---|
| hidden reference TB (summary only) | editing / reading the test |
| held-out seeds 101, 202 | overfitting to seed-1 failures |
| formal equivalence vs hidden reference | stimulus blind spots |
| mutation score of a TB | weak tests (ours: 20/20 killed) |

Note: The grade the agent sees and the grade we report are computed differently on purpose. Same idea as a train/test split.

---

## Coverage-driven agents

- Week 4: random stimulus hit 10/12 bins; wrap bins needed a biased phase
- Agent action = edit **constraints/weights**, not 500 lines of testbench
- Reward = newly hit bins per cycle, computed by code the agent can't edit
- Coverage ≠ correctness: the scoreboard must stay on
- Compare with a bandit baseline at equal simulation budget

---

## The token problem

- `tb_mac8` VCD: **1.05 MB** ≈ 300k tokens
- Local model context: 16k tokens
- `simulate()` summary: ≈ 900 characters, ≈ 1000× smaller
- Compression is interpretation: which signals, which cycles

---

## Waveform excerpt (real lab output)

```text
t_ns | rst_n din det exp_det dut.state
40 | rst_n=1 din=1 det=0 exp_det=0 dut.state=1
50 | rst_n=1 din=0 det=0 exp_det=0 dut.state=2
60 | rst_n=1 din=1 det=1 exp_det=1 dut.state=0
70 | rst_n=1 din=0 det=1 exp_det=0 dut.state=0  <-- first mismatch
```

- 4 cycles to the first mismatch; expected values from the TB model
- Includes up to 3 internal registers of the candidate
- Here: sticky `det`, and state 0 instead of 1 after `101` (overlap lost)

---

## Formal counterexample as text

```text
step 1: a=-64 b=-64 y=-128 ref_y=-128 ovf=1 ref_ovf=0  <-- assertion fails here
```

- `yosys sat -tempinduct` on a wrapper: candidate vs hidden reference
- Shortest failing trace: often clearer than the first sim mismatch
- `BOUNDED_PASS` (fifo4, depth 10) is **not** a proof

---

## Benchmarks

- **VerilogEval** (Liu et al. 2023): HDLBits-derived problems, simulation checker
- **RTLLM** (Lu et al. 2024): larger designs; syntax, function, PPA
- Read critically: contamination, test strength, spec quality, budget
- Our 6-task suite is a miniature of the method, not a benchmark

---

## Unbiased pass@k (Chen et al. 2021)

$$\widehat{\text{pass@}k} = 1 - \binom{n-c}{k}\Big/\binom{n}{k}$$

- $n=10$, $c=3$: pass@1 = 0.30, pass@5 = $1-21/252 = 0.917$
- Naive $1-(1-c/n)^5 = 0.832$ is biased
- Std. error of pass@1 at $n=10$, $p=0.5$: ≈ 0.16

```python
def pass_at_k(n, c, k):
    return 1.0 if n - c < k else 1 - comb(n - c, k) / comb(n, k)
```

---

## Spec ambiguity

| question | our spec |
|---|---|
| reset | async, active-low, immediate |
| detector output | registered, 1 cycle |
| overlap | allowed + example |
| FIFO read data | registered on read |
| full + read + write | write dropped |
| overflow | saturate, `ovf` iff clamped |

- Assume → ask (`ask_clarification` tool) → **make the spec executable**

Note: Writing the reference model inside each hidden testbench is where we found these questions. Human writes the oracle, machine writes the implementation.

---

## Lab results: success at equal budget

![success by task](../assets/week11/success_by_task.png)

Note: Held-out grading. Single-shot pass@1 and pass@5 from n=10 samples, repair loop and ReAct agent 3 seeds each with 5 RTL candidates. ReAct was not run on shift8 and fifo4 to save shared-server time.

---

## Lab results: what went wrong, and repair progress

![taxonomy](../assets/week11/failure_taxonomy.png)

![repair](../assets/week11/repair_progress.png)

Note: Single-shot failures are systematic: all 10 satadd8 samples share one bug; 19/20 fifo4+mac8 samples don't compile under Icarus 10. The repair loop gets 4 of 6 fifo4/mac8 runs past the compiler but none to PASS.

---

## What we observed

- Easy blocks 10/10; the other four 0/10 → pass@5 = pass@1 (bimodal, $p\approx0$)
- Feedback fixes **syntax**, rarely **semantics** (repair loop 0/12 on hard tasks)
- ReAct agent: seqdet 1/3, at 2–4× the calls and tokens of the loop
- Repetition: 17/48 repair candidates were exact copies, despite a warning
- LLM testbenches: 4/6 never compiled; 2/2 that ran failed the *correct* design
- Triage: right diagnosis, wrong line number; no one-line fix passed
- Oracles agreed: 0 feedback-vs-held-out, 0 sim-vs-formal disagreements

---

## Pitfalls

- Trusting a green check from a test the agent can see or edit
- Raw logs and full VCDs as feedback
- Comparing a 5-round loop with pass@1 instead of pass@5
- Calling `BOUNDED_PASS` a proof; ignoring vacuity
- Generated SystemVerilog vs Icarus 10
- Unbounded context growth (compact old RTL versions)

---

## Lab 11

- `bash labs/week11/run_all.sh --oracle-only` — oracles only, ~1 min, no LLM
- `bash labs/week11/run_all.sh` — quick: 3 tasks, all methods
- `bash labs/week11/run_all.sh --full` — pass@k experiment, 6 tasks
- Bonus: triage the Week 4 `mac8` mutants from the failing log

Next week: an agent tunes PPA of the verified RTL.
