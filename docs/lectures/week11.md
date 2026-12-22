# Week 11 — Agentic front-end: spec → RTL → verification

!!! abstract "At a glance"
    **Part 2, design thread.** In Week 4 we verified the hand-written `mac8`. This week a local
    4-billion-parameter model writes RTL from English specifications, and we build the machinery
    that decides whether to believe it: a lint that turns compiler output into short structured
    errors, a hidden reference testbench, a formal equivalence check, and a waveform and
    counterexample summarizer that fits a failure into a few hundred tokens. We then measure
    how much the feedback loop actually helps, using the pass@k metric from the code-generation
    literature, and we report the cases where it does not.
    **Lab:** [Lab 11 — Spec→RTL self-debugging agent](../tutorials/week11.md) ·
    **Slides:** [Week 11 deck](../slides/week11.html)

## Learning objectives

After this week you should be able to:

1. List the characteristic ways LLM-generated RTL fails (dialect, width and sign, latches,
   blocking vs non-blocking, non-synthesizable constructs, multiple drivers, spec misreads) and
   say which tool catches each class and which tool does not.
2. Design a generate → lint → simulate → repair loop with a fixed budget and compact,
   structured feedback, and argue when it beats independent resampling and when it does not.
3. Explain why a generator must not grade itself, and build independent oracles: hidden
   reference testbenches, held-out stimulus seeds, formal equivalence against a golden model,
   and mutation testing of generated testbenches.
4. Turn a VCD trace or a formal counterexample into a compact textual explanation that a small
   model can act on, and estimate its token cost.
5. Compute pass@k with the unbiased estimator, explain its variance at small $n$, and read
   VerilogEval/RTLLM-style results critically (contamination, test strength, spec quality).
6. Identify ambiguity in a hardware specification and choose between asking, assuming and
   encoding the assumption in an executable reference model.

## 1. Motivation: generation is cheap, belief is expensive

The front end of a digital flow turns an intent ("a 4-entry FIFO with registered read data")
into RTL that synthesis can map (Week 5) and that verification can sign off (Week 4). Writing
the first version of a small block is rarely the bottleneck for an experienced engineer.
Convincing a team that the block is correct is the bottleneck: the verification share of ASIC
effort quoted in Week 4 (roughly half) does not shrink because the RTL was typed faster.

Language models change the cost of the first step to almost zero. A 4B model on a laptop
produces a plausible 40-line module in 15–60 s on our shared server. That makes the second
step *more* important, for three reasons:

- **Volume.** If generation is free, you will generate many candidates. Every one of them
  needs a verdict.
- **Plausibility.** LLM output is fluent. It has the right indentation, comments that describe
  the intended behaviour, and port lists copied from the spec. Code review by eye, which catches
  many human mistakes because they look sloppy, is weak against fluent wrong code.
- **Correlated errors.** If the same model writes the design and the test, its misreading of
  the spec appears in both, and the test passes. Section 4 is about this failure.

The agentic answer is a loop: the model proposes, deterministic tools judge, and the judgement
goes back to the model as text. The rest of this lecture is about making each part of that
loop trustworthy and cheap enough for a small local model.

## 2. What goes wrong when an LLM writes RTL

Software code generation and RTL generation share the same models and the same mistakes in
syntax. RTL adds mistakes that have no software analogue, because the code describes hardware
that runs in parallel, has bit-accurate arithmetic, and must be synthesizable. The taxonomy
below uses examples that the course model actually produced in the lab, except where marked.

### 2.1 Dialect and tool-version errors

Models are trained on a mix of Verilog-1995, Verilog-2001, SystemVerilog and vendor dialects.
Asked for Verilog, Qwen3-4B frequently writes `typedef enum logic [1:0] {...} state_t;` and
`always_ff`. These are legal SystemVerilog. Icarus Verilog 10.3, which the course
environment ships, rejects them with `syntax error` and `invalid module item`. The lab's lint
adds a one-line hint when it detects these keywords, because the raw message ("line 18: syntax
error") does not say what is wrong. Both the generator and the lint must know the tool version.
A spec that says "Verilog-2001" is not enough on its own, and we repeat the rule in the system
prompt.

### 2.2 Width and sign errors

Verilog expression sizing is the most common source of silent RTL bugs, for people and for
models. The rules (IEEE 1364-2005 §5.4–5.5, IEEE 1800-2017 §11.6–11.8) in brief:

1. An expression is evaluated at the width of its *largest operand or its assignment target*
   (context-determined). The result is then truncated to the target.
2. If *any* operand is unsigned, the whole expression is unsigned, including comparisons.
3. Concatenation `{...}` results are always unsigned.

The model's first satadd8 attempt in our lab (single-shot, seed 1) was:

```verilog
wire [7:0] sum;              // 8 bits, unsigned
assign sum = a + b;          // a, b are signed [7:0]: carry/sign bit lost
...
if (sum > 127) ...           // unsigned compare: MSB set -> "overflow"
else if (sum < -128) ...     // -128 becomes 2^32-128 unsigned: always true
```

Two separate rules break it. The sum of two $N$-bit two's-complement numbers needs $N+1$ bits:

$$ a, b \in [-2^{N-1}, 2^{N-1}-1] \;\Rightarrow\; a+b \in [-2^N, 2^N-2], $$

so for $N=8$ the true range is $[-256, 254]$, and an 8-bit `sum` wraps. Because `sum` is
unsigned, `sum > 127` is true for every bit pattern with the MSB set. In `sum < -128` the
unsized literal is a 32-bit signed integer, but one operand is unsigned, so the comparison is
done unsigned. $-128$ becomes $2^{32}-128$, and the condition is *always* true. The module
therefore outputs either $+127$ or $-128$, with `ovf=1` for every input. It is right only
when the true sum really overflows. The hidden testbench reports 49,152 of the 65,536 input
pairs wrong, and the formal check finds the shortest counterexample, `a=0 b=0 y=-128 ref_y=0`.
A fully correct version declares `wire signed [8:0] s = a + b;`. Here the operands are signed,
the target is 9 bits wide, and sign extension happens automatically.

Neither Icarus (`-Wall`) nor Yosys (`check`) warns about either line. Verilator's `WIDTH` and
`UNSIGNED`/`CMPCONST` warnings would, but Verilator is not in our environment. The lab
therefore adds three small regex checks to `lint()` (`width_checks` in `rtlagent.py`): a sum
assigned to a target no wider than its operands, an unsigned signal compared with a negative
constant, and `{1'b0, x}` applied to a signed `x`. These are toys compared with a real linter,
but they illustrate the main design lesson of this week. **An agent can only fix what its tools
make visible.** In one of our early runs the model's second attempt widened `sum` to 9 bits but
zero-extended the operands with `{1'b0, a}`. The third rule exists because of that attempt.
Visibility is necessary but not sufficient. In the full experiment the model read the
`UNSIGNED ... declare it 'signed'` warning 15 times and never added the keyword (§9).

### 2.3 Latches

A combinational `always @*` block that does not assign a variable on every path infers a
level-sensitive latch:

```verilog
always @* if (sel) y = a;                         // latch on y
always @* begin y = 0; if (sel) y = a; end        // mux
```

Yosys reports `Latch inferred for signal ...` during `proc_dlatch`. The lab's `lint()` parses
that message and fails the lint with a one-sentence hint. Latches are common in model output for
FSM next-state logic, where the model writes a `case` without a `default` and without a default
assignment before it.

### 2.4 Blocking vs non-blocking

In a clocked block, `=` (blocking) updates immediately and `<=` (non-blocking) schedules the
update for the end of the time step. The classic failure is a shift register written with
blocking assignments:

```verilog
always @(posedge clk) begin q1 = d; q2 = q1; end    // q2 gets d: one flop, not two
always @(posedge clk) begin q1 <= d; q2 <= q1; end  // two flops
```

Cummings' SNUG-2000 paper gives the rules: non-blocking for sequential logic, blocking for
combinational logic, never both for the same variable. Models mostly follow them now. The
remaining failures are mixed styles inside one block and testbenches that drive DUT inputs with
blocking assignments at the active clock edge, which creates races. Our hidden testbenches drive
on the falling edge to avoid races.

### 2.5 Non-synthesizable constructs

`#` delays, `initial` blocks for state (on ASICs), `while` loops with data-dependent bounds,
`real`, `$display`, and `force` all simulate but do not synthesize, or synthesize to something
else. A simulate-only loop accepts them, so a synthesis-style check belongs in the loop. The
lab runs `yosys read_verilog; proc; check` as part of `lint()`. Week 12 goes further and makes
synthesis results (area, timing) part of the objective.

### 2.6 Multiple drivers

A frequent 4B-model failure in our lab is assigning the same `reg` in two `always` blocks. One
example from the lab: `det` was reset in the state-register block and set in the output block.
Icarus simulates this with last-writer-wins semantics. Yosys reports `multiple conflicting
drivers`. This class has a nasty interaction with formal tools. Conflicting drivers become
contradictory constraints in the SAT problem, so a property can be "proven" vacuously. In our
first version of the lab, `formal_check` returned `PROVEN` for a sequence detector that was
plainly wrong. The tool now refuses to report a proof when Yosys reports conflicting drivers
or logic loops. Section 6.3 explains why every formal result needs this kind of sanity check.

### 2.7 Spec misreads

The last class is semantic. The code is legal, synthesizable and lint-clean, but it implements
a different specification. Examples from the lab:

- **Synchronous instead of asynchronous reset** (`always @(posedge clk)` with `if (!rst_n)`).
  It passes every test that asserts reset only around clock edges. Our testbenches pull
  `rst_n` low 2 ns after a falling edge and check immediately.
- **Lost overlap in a sequence detector.** After detecting `101`, the FSM returns to the idle
  state instead of the "seen 1" state, so `10101` produces one detection instead of two.
- **Extra latency.** The output is registered twice, so `det` arrives one cycle late.
- **Sticky outputs.** The model sets `det <= 1` in one branch and never clears it.

Only a test that knows the intended behaviour catches these. That test is the subject of
Section 4.

## 3. The generate → lint → simulate → repair loop

### 3.1 The loop as a state machine

```text
        spec ──► GENERATE ──► LINT ──fail──► feedback ──┐
                    ▲          │ok                       │
                    │          ▼                         │
                    │       SIMULATE (hidden TB) ──fail──┤
                    │          │pass                     │
                    │          ▼                         │
                    │        DONE                        │
                    └──────── budget left? ◄─────────────┘
```

Each arrow back to GENERATE costs one LLM call and produces one RTL *candidate*. We fix a
budget $B$ of candidates (5 in the lab) and compare strategies at equal $B$. AutoChip (Thakur
et al., 2023) and RTLFixer (Tsai et al., 2023) are published instances of this loop. The
software precedent is "self-debugging" (Chen et al., 2023), where a model is shown execution
results and asked to explain and fix its code.

We implement it two ways:

- **Scripted repair loop** (`repair_loop()`): the control flow is fixed Python. The model only
  writes code. Each round its context is rebuilt from (spec, latest code, latest feedback), so
  the prompt stays below about 2k tokens no matter how many rounds run.
- **ReAct agent** (`react_agent()`): the model chooses when to call `write_rtl`, `lint` and
  `simulate` (Week 8's `acd.Agent`). This gives more freedom. The model can lint before
  simulating, or re-simulate after a small edit. Its context grows with the history, so a
  harness wrapper replaces every older `write_rtl` code argument with a placeholder before
  each call.

### 3.2 A simple model of when feedback helps

Let $p$ be the probability that one independent sample is correct. With $k$ independent samples
and a perfect oracle, at least one is correct with probability

$$ P_\text{sample}(k) = 1-(1-p)^k. $$

A repair loop is a Markov chain. Suppose the first candidate is correct with probability $p$,
and each later round turns a wrong candidate into a correct one with probability $q$, the
*repair rate given feedback*. Then

$$ P_\text{repair}(k) = 1-(1-p)(1-q)^{k-1}. $$

Feedback pays off when $q > p$, that is, when a model shown the failure fixes it more often
than a fresh sample is right. For tasks the model already "knows" ($p$ near 1), both reach 1.
For tasks where the model has a systematic misconception ($p \approx 0$, e.g. signed
arithmetic for a 4B model), resampling does not help. Feedback helps only if the feedback
exposes the misconception, which is what the width lint in Section 2.2 is for. A third regime
appears often in practice: the model *changes* code in response to feedback without fixing it,
or fixes one bug and introduces another, so $q$ is small and repair is no better than resampling.
Our measured results are in Section 9.

### 3.3 Designing compiler feedback for a small model

Raw `iverilog` output for one missing semicolon can be ten lines of cascading errors, some
pointing at the testbench. What we feed back instead:

```json
{"ok": false, "stage": "iverilog",
 "errors": ["line 4: syntax error  | code: assign sum = a + b"],
 "hint": "..."}
```

The rules (same as Week 8, applied to compilers):

1. **First errors only** (at most 5). Later errors are usually consequences of the first.
2. **Line number plus the source line**. Small models are poor at counting lines.
3. **Strip absolute paths and tool banners.** They waste tokens and leak directory names.
4. **Separate stages** (`iverilog`, `yosys`, interface check) so the model knows whether it
   has a syntax problem or a structural one.
5. **Add a hint only for unambiguous classes** (latch, port mismatch, SystemVerilog keyword
   under Icarus 10, multiple drivers, an undriven output). A wrong hint is worse than none.
   The lab keeps a small table of (error pattern → fix hint) entries, each added after we saw
   the model stuck on that error: `always @posedge clk` without parentheses, a declaration
   inside an `always` block, assigning a `wire` in an `always` block, the literal `4'b15`.
   This is a hand-built version of RTLFixer's retrieval of fix guidance by error category.
6. **Interface check against the spec.** Port names, directions and widths are compared with
   the task's port table. This catches the common "renamed `rst_n` to `reset`" error before
   simulation produces a confusing compile error inside the hidden testbench.

## 4. Testbench and SVA generation, and the danger of self-grading

### 4.1 Models can write tests

Asking a model for a testbench or for SystemVerilog assertions is a natural extension.
Published work generates assertions from specifications and RTL (Kande et al., 2023;
Orenes-Vera et al., 2023). Industrial tools now offer the same. Generated tests are useful as
*additional* stimulus and as a way to make a spec concrete. They are dangerous as the *only*
judge of a generated design.

### 4.2 Why a generator must not grade itself

Let $E_D$ be the event "the design is wrong" and $E_T$ the event "the test misses the bug".
A test accepts a wrong design with probability $P(E_T \mid E_D)$. If test and design came from
independent sources, this is the test's ordinary miss rate. If they came from the same model
with the same misreading of the spec, the errors are correlated. The test encodes the same
wrong behaviour, and $P(E_T \mid E_D)$ approaches 1 for exactly the bugs that matter. An agent
that writes the RTL, writes the testbench, and reports "all tests pass" has measured its own
consistency, not its correctness. Optimization against such a grader is a form of reward
hacking (Week 8): the agent can also weaken the test, delete a failing check, or special-case
the test vectors.

### 4.3 Independent oracles

The lab uses four mechanisms, and they generalize:

1. **Hidden reference testbench.** The agent receives only a compact summary of the test
   (PASS/FAIL, first mismatches, waveform excerpt). It never sees the testbench file and cannot
   modify it. This is how VerilogEval and RTLLM evaluate (Section 7).
2. **Held-out stimulus seeds.** During the loop, `simulate()` runs seed 1. The *grade* reruns
   the testbench with seeds 101 and 202. A design that was tuned to the failures of seed 1 (in
   the extreme, one that special-cases the observed vectors) fails the held-out seeds. In the
   lab we count disagreements between feedback-seed and held-out results. It is the same
   train/test split you would use for any learned model.
3. **Formal equivalence against a golden model.** `formal_check()` builds a wrapper in the
   Week 4 property style. It drives the candidate and a hidden reference with the same inputs,
   asserts on every clock that all outputs match, and runs `yosys sat -tempinduct`. `PROVEN`
   means equivalence for *all* input sequences. `FAIL` comes with a counterexample. For `mac8`
   we reuse the hand-written Week 4 properties P1–P5 directly. Formal gives a second opinion
   whose blind spots (Week 4: properties never written, vacuity) are different from simulation's
   (inputs never generated).
4. **Mutation score of a generated test.** Before trusting an LLM-written testbench, run it on
   the reference design (it must pass: no false alarm) and on known-bad mutants (it should
   fail them). Our hidden testbenches kill 20 of 20 mutants, and formal also kills 20 of 20.
   The lab measures the same numbers for LLM-written testbenches and asks how many of the
   model's own wrong designs its own testbench would have accepted.

The general principle: **the oracle must be independent of the generator**, in authorship,
in information, and in the agent's ability to modify it.

## 5. Coverage-driven verification agents

In Week 4, 2,000 cycles of constrained-random stimulus on `mac8` hit 10 of 12 coverage bins.
The two accumulator wrap-around bins stayed empty until a biased phase drove long runs of
large same-sign products. Closing such holes is a search problem: choose stimulus constraints
that maximize newly hit bins per simulated cycle. That makes it a natural task for an agent.

A coverage agent's loop:

1. Read the coverage report as structured data: `{"bin": "wrap positive", "hits": 0}`, ...
2. Propose a constraint change: bias `en=1, clr=0`, operands near −128.
3. Simulate, measure newly hit bins, and keep or revert the change. This is the same
   propose-evaluate loop as the BO of Week 9, with "new bins" as the reward.

Two cautions. First, **coverage is not correctness**. A coverage agent with write access to the
testbench can reach 100% by weakening the checker, or by counting bins without checking
outputs. The reward must be computed by code the agent cannot edit, and the scoreboard must
stay on. Second, the action space should be *constraints*, not free-form testbench code. A
small model is much more reliable when it edits a table of weights than when it rewrites a
500-line testbench. Published ML-for-coverage work generally finds that the closure speed-up
comes from biasing stimulus toward hard bins, which a simple bandit can also do. As in every
agent week, a non-LLM baseline at equal simulation budget is required.

## 6. Waveform and counterexample triage

### 6.1 The token problem

The VCD from one run of the Week 4 `mac8` testbench is 1.05 MB. At roughly 3–4 characters per
token, that is about 300k tokens, 20 times the 16k context of our local model. A failure
report has to be *compressed* before a model can use it. Compression is also
*interpretation*: you choose which signals and which cycles matter.

### 6.2 The excerpt recipe used in the lab

`simulate()` returns, on failure:

1. **The first $N=3$ mismatch lines**, printed by the testbench with time, cycle, got vs
   expected, and the inputs sampled at the preceding clock edge. The *first* mismatch matters
   most. Later ones are usually consequences of it.
2. **A cycle table of the last 4 cycles up to the first mismatch**, sampled just before each
   falling edge, where the testbench compares. It contains the DUT inputs, the outputs, the
   model's *expected* outputs (from the testbench's `exp_*` registers), and up to three
   internal registers of the candidate. For a sequence detector this shows the FSM state the
   model chose, next to the input bit:

```text
t_ns | rst_n din det exp_det dut.state
40 | rst_n=1 din=1 det=0 exp_det=0 dut.state=1
50 | rst_n=1 din=0 det=0 exp_det=0 dut.state=2
60 | rst_n=1 din=1 det=1 exp_det=1 dut.state=0
70 | rst_n=1 din=0 det=1 exp_det=0 dut.state=0  <-- first mismatch
```

   An engineer reads it in seconds: `det` stays high after the detection (sticky output), and
   the state returned to 0 instead of 1 after `101` (overlap lost). The whole `simulate()`
   result is about 900 characters, roughly 1000× smaller than the VCD.
3. **Signed decimal values with labels**, not binary strings. A small model compares
   `acc=65513 exp_acc=-23` much more reliably than two 20-bit binary strings, and the number
   itself (−23 + 65536) is a strong hint that the sign extension is missing.

### 6.3 Formal counterexamples

A failing `yosys sat -tempinduct` proof prints a table of every signal at every time step. We
keep the inputs and, for each output, the candidate's value next to the reference's:

```text
step 1: a=-64 b=-64 y=-128 ref_y=-128 ovf=1 ref_ovf=0  <-- assertion fails here
```

This trace is the *shortest* failing input sequence the solver found, so it is often more
useful than the first simulation mismatch. In this example, which comes from one of the lab's
satadd8 mutants, $-64 + -64 = -128$ is representable, so `ovf` must stay 0. The candidate flags
overflow at the boundary, an off-by-one in the comparison. Two cautions:

- **BMC depth.** For `fifo4` induction does not converge within our depth of 10 steps.
  Unreachable states of the memory differ between implementations. The tool then reports
  `BOUNDED_PASS`, meaning no counterexample within 10 cycles, not a proof. The lab never calls
  that `PROVEN`.
- **Vacuity.** A proof is only as good as its constraints (Section 2.6). Before reporting a
  proof, check that the design has no conflicting drivers or combinational loops, and in
  production flows also run cover properties that show the assertions can fire.

## 7. Benchmarks and pass@k

### 7.1 VerilogEval and RTLLM

**VerilogEval** (Liu et al., ICCAD 2023) contains problems derived from the HDLBits tutorial
site. Each has a natural-language description (the "Human" set, 156 problems) or a
machine-generated one, a reference solution, and a simulation-based checker that compares
the candidate with the reference over test stimulus. **RTLLM** (Lu et al., ASP-DAC 2024)
collects larger designs (arithmetic units, FIFOs, small processor components) with specs and
testbenches, and evaluates syntax, functionality, and post-synthesis PPA. Both report pass@k.
Our lab suite of six tasks is a miniature of the same methodology, not a benchmark: six
problems are too few for any statistical claim beyond "this model fails these classes".

How to read benchmark numbers critically:

- **Contamination.** HDLBits solutions are public and likely in the training data of most
  models. A high score can partly reflect memorization.
- **Test strength.** A checker with weak stimulus overestimates pass rates. Run the checker on
  mutants (Section 4.3) to measure its strength.
- **Spec quality.** Many benchmark failures are ambiguous specs, not model errors (Section 8).
- **Budget.** pass@10 with no feedback, and success within 10 rounds of feedback, are
  different metrics. Report both at equal candidate budgets.

### 7.2 The unbiased pass@k estimator

pass@k is the probability that at least one of $k$ samples is correct. Estimating it as
$1-(1-\hat p)^k$ with $\hat p=c/n$ is biased, because it is a nonlinear function of $\hat p$.
Chen et al. (2021) draw $n \ge k$ samples, count $c$ correct ones, and use the
probability that a random size-$k$ subset of the $n$ samples contains at least one correct one:

$$ \widehat{\text{pass@}k} = 1 - \frac{\binom{n-c}{k}}{\binom{n}{k}}, $$

averaged over problems. It is unbiased for each problem. Worked example: $n=10$, $c=3$:

$$ \text{pass@}1 = 1-\tfrac{\binom{7}{1}}{\binom{10}{1}} = 0.30,\qquad
   \text{pass@}5 = 1-\tfrac{\binom{7}{5}}{\binom{10}{5}} = 1-\tfrac{21}{252} = 0.917. $$

The naive formula gives $1-0.7^5=0.832$ for pass@5. Compute it with `math.comb`, or with the
product form $1-\prod_{i=n-c+1}^{n}(1-k/i)$ for large $n$. `rtlagent.pass_at_k` is the
three-line implementation tested in `tests/test_week11.py`.

**Variance.** With $n=10$ samples, pass@1 $= c/10$ has standard error
$\sqrt{p(1-p)/10} \approx 0.16$ at $p=0.5$. One task's pass@1 from ten samples is a rough
number. Differences between methods at the level of one or two tasks are noise unless they
repeat over seeds and tasks.

## 8. Specification ambiguity

Writing the six lab specs exposed ambiguity at every step. Each of these choices changes the
correct RTL:

| question | choices | our spec says |
|---|---|---|
| reset | sync / async; active high / low | async, active-low, immediate |
| sequence detector output | Mealy (combinational) / Moore / registered Mealy | registered, high for one cycle after the edge that samples the last bit |
| overlap | allowed / not | allowed, with an example |
| FIFO read data | show-ahead / registered | registered on read, holds otherwise |
| full FIFO, read and write together | write dropped / pass-through | write dropped (full is evaluated before the edge) |
| adder overflow | wrap / saturate; flag meaning | saturate, `ovf`=1 iff clamped |
| `mac8` clear vs enable | priority | `clr` wins |

Three ways to deal with ambiguity, in increasing order of robustness:

1. **Assume and document.** The model chooses. It rarely says which choice it made.
2. **Ask.** An agent can be given an `ask_clarification(question)` tool. This is valuable
   when the answer exists somewhere (a human, an architecture document). It needs an
   autonomy policy (Week 13) so the agent does not ask about everything.
3. **Make the spec executable.** A reference model (our hidden testbenches contain one, written
   from the English text) turns every choice into a concrete behaviour. Writing that model is
   where most of the ambiguities above were found. It is the best use of an engineer's time
   in an LLM-assisted front end: the human writes the oracle, the machine writes the
   implementation.

Examples are cheap and among the most effective disambiguators for small models, but they are
not sufficient. The `seqdet` spec states explicitly that "1,0,1,0,1 contains two detections".
Even so, one of the model's single-shot samples returned to the idle state after every
detection, which removes overlap, and another kept the "seen 10" state on a 0 input instead of
returning to idle. Only the reference model in the hidden testbench exposes these choices.

## 9. Worked example: what our 4B model did

The lab runs Qwen3-4B-Instruct (Q4_K_M, local llama.cpp server) on six tasks of increasing
difficulty. Grading always uses held-out testbench seeds, and the formal check is reported
next to it. Details and the exact logs are in the
[tutorial](../tutorials/week11.md#step-6-the-full-passk-experiment).

| task | single-shot pass@1 ($n=10$) | single-shot pass@5 | repair loop, $B=5$ (3 seeds) | ReAct agent, $B=5$ (3 seeds) |
|---|---|---|---|---|
| counter4 | 1.0 | 1.0 | 3/3 | 3/3 |
| shift8 | 1.0 | 1.0 | 3/3 | not run |
| satadd8 | 0.0 | 0.0 | 0/3 | 0/3 |
| seqdet | 0.0 | 0.0 | 0/3 | 1/3 |
| fifo4 | 0.0 | 0.0 | 0/3 | not run |
| mac8 | 0.0 | 0.0 | 0/3 | 0/3 |

![success by task](../assets/week11/success_by_task.png)

What the numbers say, and what they do not:

- **The suite is bimodal for this model.** The two textbook blocks pass in 10 of 10 samples.
  The four others pass in 0 of 10. For a 4B model, pass@k with no feedback is a step
  function of task difficulty, and pass@5 adds nothing to pass@1. Each task's failures are
  *systematic*. All ten `satadd8` samples contain the identical `wire [7:0] s` bug, and all
  ten `mac8` and nine `fifo4` samples declare variables inside `always` blocks, which Icarus 10
  rejects. This is the $p \approx 0$ regime of §3.2.

![failure taxonomy](../assets/week11/failure_taxonomy.png)

![repair progress](../assets/week11/repair_progress.png)

- **Feedback repaired the syntax, not the semantics.** In the repair loop, compiler feedback
  with line, code and hint got 4 of 6 `fifo4`/`mac8` runs past the compiler. Those designs
  then failed simulation, at 490 of 615 FIFO checks and about 2,000 of 2,207 `mac8` checks,
  and none reached zero. The model also often *undid* a fix in a later round and fell back to
  a compile error (repair-progress figure below).
- **Repetition is the dominant failure.** In our first version of the loop, 18 of 36 repair
  candidates were exact copies of an earlier candidate. After we added an explicit
  "IDENTICAL to version N" warning and a one-line history, it was still 17 of 48. Small
  models at $T=0.7$ collapse onto one answer, and a warning does not move them.
- **The ReAct agent solved one task the loop never solved:** `seqdet`, 1 run of 3. Looking at
  the trace tempers the result. The agent's first version was already correct. It rewrote it
  twice without running anything, "fixing" bugs it imagined, and happened to stay correct.
  In other runs the agent re-ran `lint` on unchanged code while describing edits it had not
  made, and stopped early with an explanation instead of using its remaining budget.
- **Equal budget is not equal cost.** A ReAct run used 9–11 LLM calls and 20–44k prompt
  tokens for 2–5 candidates. A repair-loop run used 5 calls and about 6k tokens.
- **The independent oracles never disagreed with each other where both applied.** There was
  no feedback-seed PASS that failed the held-out seeds, and every held-out PASS was formally
  `PROVEN`. Every failing design got either `FAIL` with a short counterexample or `ERROR`. The
  `ERROR` designs did not parse, or had conflicting drivers (the vacuity guard). Across 90
  graded attempts that is 30 PASS/PROVEN, 33 FAIL/FAIL and 27 FAIL/ERROR.
- **The model cannot grade itself.** Of six LLM-written testbenches (counter4, satadd8, seqdet,
  two seeds each), four never compiled, even after two rounds of compile-error feedback. The two
  `seqdet` testbenches that ran *failed the correct reference design*. One of them *passed* 2
  of the model's 10 wrong single-shot designs. It was anti-correlated with correctness.
- **Bug triage is easier than generation.** Given the failing log, waveform excerpt and
  formal counterexample of the Week 4 mutants, the model named the right construct in most
  runs. For `BUG_SEXT` it explained the missing sign extension correctly but cited the line
  below it. For `BUG_PRIO` it picked a faulty line in 2 of 3 runs. None of its one-line
  "fixes" made the testbench pass. The trivial heuristic baseline (first non-constant
  assignment to the first mismatching signal) was within one line of the bug for 2 of 3
  mutants.

Six tasks and three seeds are far too few to rank methods. The robust conclusions are
qualitative. Feedback helps with *syntax* far more than with *semantics* at this model size.
Repetition and imagined edits are the characteristic agent failures. And every claim of
success has to come from an oracle the model cannot see. A larger local model
(Qwen2.5-Coder-7B or a 30B MoE, see [Offline local agents](../offline-agents.md)) is the
first thing to try in the exercises.


## 10. Common pitfalls

- **Trusting a green check from a test the agent can see or edit.** Keep the oracle hidden
  and read-only, and grade with stimulus the agent never saw.
- **Feeding back raw logs.** Ten cascaded compiler errors and a 1 MB VCD do not fit, and the
  first error is the one that matters.
- **Comparing feedback loops to single samples at unequal budget.** A 5-round repair loop
  must be compared with pass@5, not pass@1.
- **Calling a bounded check a proof.** `BOUNDED_PASS` at depth 10 says nothing about cycle
  11.
- **Ignoring tool versions.** Generated SystemVerilog fails on Icarus 10. Generated Verilog
  that relies on simulator-specific X semantics behaves differently in synthesis.
- **Letting the context grow without bound.** Each full RTL version in the history costs
  300–600 tokens. Compact old versions or rebuild the prompt each round.
- **Reporting pass@k from a handful of samples as if it were precise.** State $n$ and the
  standard error.

## 11. Connection to the physics half

The design thread continues: the `mac8` regenerated here from an English spec is checked
against the same Week 4 properties that the hand-written RTL satisfies. Next week's PPA agent
starts from verified RTL. Correctness gates every physical metric: an `acc` that wraps at 16
bits instead of 20 is smaller, faster and lower-power, and wrong. RTL style choices made by
a generator also have physical consequences that Weeks 5–6 measured. A saturating adder
costs a comparator and two muxes beyond the adder. A FIFO written with a shifting register
array instead of pointers toggles every entry on every read, which raises switching power
($P=\alpha C V^2 f$, Week 5). The verification oracle tells you the design is correct, and the
synthesis and STA flow tells you what that correctness costs.

## Key references

- M. Chen et al., "Evaluating Large Language Models Trained on Code," arXiv:2107.03374, 2021
  (Codex, HumanEval, unbiased pass@k estimator).
- M. Liu, N. Pinckney, B. Khailany, H. Ren, "VerilogEval: Evaluating Large Language Models for
  Verilog Code Generation," ICCAD 2023.
- Y. Lu, S. Liu, Q. Zhang, Z. Xie, "RTLLM: An Open-Source Benchmark for Design RTL Generation
  with Large Language Model," ASP-DAC 2024.
- S. Thakur et al., "Benchmarking Large Language Models for Automated Verilog RTL Code
  Generation," DATE 2023.
- S. Thakur, J. Blocklove, H. Pearce, B. Tan, S. Garg, R. Karri, "AutoChip: Automating HDL
  Generation Using LLM Feedback," arXiv:2311.04887, 2023.
- Y. Tsai, M. Liu, H. Ren, "RTLFixer: Automatically Fixing RTL Syntax Errors with Large Language
  Models," arXiv:2311.16543, 2023 (DAC 2024).
- X. Chen, M. Lin, N. Schärli, D. Zhou, "Teaching Large Language Models to Self-Debug,"
  arXiv:2304.05128, 2023.
- R. Kande et al., "LLM-assisted Generation of Hardware Assertions," arXiv:2306.14027, 2023.
- M. Orenes-Vera, M. Martonosi, D. Wentzlaff, "Using LLMs to Facilitate Formal Verification of
  RTL," arXiv:2309.09437, 2023.
- S. Yao et al., "ReAct: Synergizing Reasoning and Acting in Language Models," ICLR 2023.
- C. E. Cummings, "Nonblocking Assignments in Verilog Synthesis, Coding Styles That Kill!,"
  SNUG 2000.
- IEEE Std 1364-2005 (Verilog) §5 expressions; IEEE Std 1800-2017 (SystemVerilog) §11.6–11.8
  expression bit lengths and signedness.
- Yosys manual: `sat`, `proc`, `check`, `chformal` commands. Icarus Verilog documentation.

## Review questions

1. `wire [8:0] s = {1'b0, a} + {1'b0, b};` with `a`, `b` declared `signed [7:0]`. Give the
   value of `s` for `a = -1, b = -1`, and say whether `s < 0` can ever be true. Fix it with one
   change to the declaration and one to the expression.
2. A repair loop has first-candidate success $p=0.2$ and repair rate $q=0.5$. Independent
   sampling has the same $p$. Compute $P_\text{repair}(5)$ and $P_\text{sample}(5)$. For which
   $q$ are they equal?
3. You draw $n=10$ samples and $c=1$ is correct. Compute the unbiased pass@1, pass@5 and
   pass@10, and the naive $1-(1-c/n)^k$ for $k=5$. Which is right, and why?
4. An agent writes both a FIFO and its testbench and reports PASS. List three independent
   checks you would run before believing it, and the class of bug each one catches that the
   others might miss.
5. A formal equivalence check of a candidate FIFO against the reference returns `BOUNDED_PASS`
   at depth 10. A colleague proposes adding `assume (count == r_count);` to make induction
   converge. Explain why that assumption can hide real bugs, and what an auxiliary invariant
   (a strengthening *assertion* about matching memory contents) would look like instead.
6. Rewrite the `seqdet` spec of the lab so that a Mealy (combinational) output is the correct
   answer. Which of the hidden testbench's checks must change, and what does the waveform
   excerpt look like for a registered implementation tested against the new spec?
