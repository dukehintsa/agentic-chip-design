# Week 4 — Digital logic, RTL coding and verification

!!! abstract "At a glance"
    **Part 1, design thread.** We stop treating `mac8` as a black box: we write RTL the way synthesis
    tools expect it, then try to break it with a self-checking constrained-random testbench,
    functional coverage, injected bugs, a formal property proof (BMC + k-induction) and a
    combinational equivalence check. Everything runs on Icarus Verilog and Yosys.
    **Lab:** [Lab 4 — RTL, testbench, formal](../tutorials/week04.md) ·
    **Slides:** [Week 4 deck](../slides/week04.html)

## Learning objectives

After this week you should be able to:

1. Write synthesizable Verilog/SystemVerilog for datapaths, FSMs and memories, and predict what
   hardware each construct infers (flip-flop, latch, mux, RAM).
2. Explain the simulation event model well enough to justify the "non-blocking for sequential,
   blocking for combinational" rule, and to spot race conditions in testbenches.
3. Choose a reset strategy (synchronous vs asynchronous, asserted asynchronously and released
   synchronously) and explain the basic clock-domain-crossing hazards and the two-flop synchronizer.
4. Build a self-checking testbench: stimulus, reference model, scoreboard, functional coverage,
   reproducible seeds; and explain why constrained-random stimulus still needs coverage feedback.
5. Read and write SystemVerilog assertions (immediate and concurrent, implication, sequences) and
   translate them into the `$past`-style subset that open-source Yosys proves.
6. State what bounded model checking and k-induction prove (and do not prove), and set up a
   combinational equivalence check with a miter.

## 1. Why verification dominates

A wrong transistor-level model costs you accuracy; a wrong RTL line costs you a mask set. Industry
surveys (the Wilson Research Group functional verification studies, published by Siemens EDA every
two years) consistently report that verification consumes roughly half of an ASIC project's effort,
and that a majority of designs still need more than one silicon spin, with logic/functional flaws
the leading cause. The asymmetry is simple: the design is one description; verification must argue
about *all* input sequences that description can see.

For `mac8` the input space per cycle is $2^{8+8+2}=2^{18}$ combinations (a, b, en, clr), and the
state space is $2^{20+8+8}=2^{36}$ register values. Exhaustive simulation of even a *single* cycle
from every state is $2^{54}$ cases — about $2\times10^{16}$. At $10^6$ cycles/s that is roughly
600 years. Three complementary answers exist and we use all three this week:

| approach | question it answers | cost | blind spot |
|---|---|---|---|
| simulation (directed + random) | "does it work on the inputs I tried?" | cheap per cycle | inputs you never generated |
| functional coverage | "did I try the cases I care about?" | cheap | cases you never thought to list |
| formal property checking | "can *any* input sequence violate P?" | exponential worst case | properties you never wrote |
| equivalence checking | "do two descriptions compute the same function?" | exponential worst case | bugs present in both |

## 2. RTL that synthesizes: the subset and its idioms

Verilog was designed as a *simulation* language; synthesis tools recognize a subset of it by
pattern. Knowing the patterns is what lets you predict the hardware.

### 2.1 What synthesizes and what does not

- **Synthesizable:** continuous `assign`; `always @(posedge clk ...)` (flip-flops);
  `always @*` / `always_comb` (combinational logic); `if/case`; `for` loops with constant bounds
  (unrolled); functions without timing; parameters and `generate`; arrays (registers or memories).
- **Ignored or rejected:** `#delay` (ignored by synthesis — a classic simulation/synthesis
  mismatch), `initial` blocks (ignored by ASIC flows; FPGA flows may use them as power-up values),
  `$display`, `wait`, `fork/join`, dynamic objects, real numbers.
- **Inferred by accident:** a *latch* whenever a combinational block does not assign a variable on
  every path. `always @* if (sel) y = a;` is a latch, because when `sel==0` the language says `y`
  keeps its value. Use a default assignment at the top of every combinational block, or
  `always_comb` (tools warn on latch inference).

### 2.2 Blocking vs non-blocking: the event model

Within one simulation time step the IEEE 1800 scheduler evaluates the *active* region (blocking
assignments, right-hand sides of non-blocking assignments, continuous assigns) and only later the
*NBA* region, where non-blocking left-hand sides are updated. Hence:

```verilog
always @(posedge clk) begin  a <= b;  b <= a;  end   // swap: both RHS sampled first
always @(posedge clk) begin  a  = b;  b  = a;  end   // both end up equal to old b
```

And across blocks, blocking assignments in two clocked processes race: the result depends on which
process the simulator schedules first, while the synthesized hardware is always the "sample then
update" behaviour. The rules from Cummings' classic SNUG paper are worth memorising:

1. Sequential logic (clocked `always`): **non-blocking** `<=`.
2. Combinational logic (`always @*`): **blocking** `=`.
3. Never mix both kinds of assignment to the same variable; never assign a variable from two
   `always` blocks.
4. Testbenches: drive DUT inputs away from the active clock edge (our testbench drives on the
   falling edge) or with non-blocking assignments, so DUT and TB never race.

`mac8.v` follows rule 1: every register is updated with `<=` in one `always @(posedge clk or
negedge rst_n)` block.

### 2.3 Datapath, control and FSM coding styles

A digital block is usually a **datapath** (registers, adders, multipliers, muxes; wide, regular)
steered by a **controller** (an FSM; narrow, irregular). `mac8` is pure datapath with two control
inputs; its controller lives in the systolic-array sequencer (Week 7).

FSMs are written in one of two common styles:

=== "Two-process (recommended for clarity)"

    ```verilog
    typedef enum logic [1:0] {IDLE, LOAD, RUN, DONE} state_t;
    state_t state, nxt;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) state <= IDLE; else state <= nxt;          // state register
    always_comb begin                                          // next-state + outputs
        nxt = state; busy = 1'b0;                              // defaults: no latches
        case (state)
            IDLE: if (start)        nxt = LOAD;
            LOAD: begin busy = 1;   nxt = RUN;  end
            RUN : begin busy = 1;   if (cnt == 0) nxt = DONE; end
            DONE:                   nxt = IDLE;
        endcase
    end
    ```

=== "One-process (registered outputs)"

    ```verilog
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin state <= IDLE; busy <= 0; end
        else case (state)
            IDLE: if (start) begin state <= LOAD; busy <= 1; end
            ...
        endcase
    ```

A **Moore** machine's outputs depend only on the state (glitch-free if registered); a **Mealy**
machine's outputs also depend on the inputs (one cycle earlier, but combinational paths go
straight through the block, which matters for timing in Week 5). State **encoding** is a synthesis
choice: binary ($\lceil\log_2 N\rceil$ flops), one-hot ($N$ flops, shallow next-state logic,
popular on FPGAs), Gray (one bit changes per transition, useful when the state crosses clock
domains). Yosys' `fsm` pass extracts and re-encodes FSMs it recognises; commercial tools do the same.

### 2.4 Memories

```verilog
reg [7:0] mem [0:255];
always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
    rdata <= mem[raddr];          // synchronous read: maps to an SRAM macro
end
```

Synchronous-read memories map onto SRAM macros (in SKY130: OpenRAM-generated macros) or, if small,
onto flip-flop arrays plus a read mux; Yosys' `memory` passes make that decision. An asynchronous
read (`assign rdata = mem[raddr];`) can only be a register file. Specify **read-during-write**
behaviour (old data, new data or don't-care) explicitly — the three options are different hardware,
and simulation silently picks one. A flip-flop memory of 256×8 costs about 2,048 × 20 µm² ≈ 0.04 mm²
of `dfxtp_1` cells (20.02 µm² each in sky130_fd_sc_hd) before the write-enable and read muxes; an SRAM macro is several times denser.

### 2.5 Reset strategy

| | synchronous reset | asynchronous reset |
|---|---|---|
| RTL | `always @(posedge clk) if (rst) q <= 0;` | `always @(posedge clk or negedge rst_n) if (!rst_n) q <= 0;` |
| cell | plain DFF + AND gate in the D path | DFF with reset pin (sky130 `dfrtp`) |
| works without clock | no | yes |
| timing | reset is an ordinary data path | **recovery/removal** checks on reset release |

The robust industrial pattern is **asynchronous assertion, synchronous de-assertion**: the reset
reaches every flop immediately, but its *release* passes through a two-flop synchronizer in each
clock domain, so all flops leave reset in the same cycle and recovery/removal checks are met.
`mac8` uses an asynchronous active-low reset; in Week 5 you will see OpenSTA report a *recovery*
check on `rst_n` → `dfrtp/RESET_B`. Datapath registers that are always written before being read do
not need reset at all — omitting it saves area and reset-tree buffering.

### 2.6 Clock-domain-crossing basics

A flip-flop whose input changes inside its setup/hold window may go **metastable**: its output
hovers near $V_{DD}/2$ and resolves after a random time. The standard first-order model gives the
mean time between failures of a synchronizer with resolution time $t_r$:

$$
\mathrm{MTBF} = \frac{e^{t_r/\tau}}{T_0\, f_{clk}\, f_{data}},
$$

where $\tau$ is the regeneration time constant of the latch (tens of ps in modern CMOS) and $T_0$
an effective window. With illustrative values $\tau=T_0=20$ ps, $f_{clk}=500$ MHz and
$f_{data}=50$ MHz: a single flop leaving $t_r=0.5$ ns gives MTBF ≈ 1.7 days; a second flop adding
one clock period ($t_r≈1.6$ ns after subtracting overheads) gives ≈ $3.5\times10^{21}$ years. That
exponential is why the **two-flop synchronizer** is the default for single-bit signals.

Multi-bit values must not be synchronized bit by bit (bits resolve in different cycles). Use a
**handshake** (req/ack, each synchronized), a **Gray-coded** counter (one bit changes at a time;
the asynchronous-FIFO pointer trick), or an **asynchronous FIFO**. CDC is checked by structural
CDC tools, not by ordinary simulation or STA — STA treats crossings between asynchronous clocks
as false paths (`set_clock_groups -asynchronous`, Week 5).

## 3. Simulation-based verification

### 3.1 Testbench architecture

```
 seed ─► stimulus generator ─► driver ─► DUT ─► monitor ─┐
           (constraints)          │                      ▼
                                  └────► reference ─► scoreboard ─► PASS/FAIL
                                         model            │
                                  coverage collector ◄────┘
```

- **Directed tests** check known answers (`3*4 = 12`, "clear wins over enable"). They are readable
  and document the spec, but only cover what the author imagined.
- **Constrained-random tests** draw legal stimulus from distributions. Constraints keep it legal
  and *bias* it toward interesting regions (corner values, rare control combinations).
- The **reference model** computes the expected outputs independently of the RTL — ideally written
  by a different person, in a different style (our model uses Verilog `integer` arithmetic and an
  explicit modulo-$2^{20}$ wrap; the RTL uses sign-extended 20-bit vectors).
- The **scoreboard** compares DUT and model *every cycle*; reporting the first mismatch with the
  cycle number and inputs is what makes failures debuggable.
- **Reproducibility:** all randomness flows from one seed (`+seed=N`). A failing seed is a
  regression test forever.

UVM (IEEE 1800.2) industrialises this architecture with classes, factories and phases; we build the
same pieces in about 250 lines of plain Verilog, because Icarus 10 does not support classes,
covergroups or concurrent assertions.

### 3.2 Coverage: code vs functional

*Code coverage* is measured automatically from the RTL: line, branch/condition, toggle and FSM
state/transition coverage. It tells you which code was *exercised*, not whether its *results were
checked*, and it cannot see missing code (an unimplemented feature has 100% code coverage).

*Functional coverage* is written by the verification engineer from the spec: **bins** (values or
events that must be seen) and **crosses** (combinations). For `mac8` we use 12 bins:

| group | bins | why |
|---|---|---|
| control `{clr,en}` | 00, 01, 10, 11 | `clr` must win when both are 1 |
| operand signs while accumulating | ++, +−, −+, −− | sign-extension bugs only show for negative products |
| corner | $(-128)\times(-128)=16384$ | the only product that needs all 16 bits positive |
| wrap | positive overflow, negative overflow | the 20-bit accumulator must wrap modulo $2^{20}$ |
| reset | asynchronous reset mid-cycle | outputs clear without a clock edge |

Coverage turns random testing into a closed loop. In the lab, 2,000 cycles of constrained-random
stimulus reach 10/12 bins: they never overflow the accumulator. That is not bad luck. The
accumulator range is $\pm 2^{19}=\pm524{,}288$; the largest product magnitude is 16,384, so at least
32 consecutive same-sign maximal products with no `clr` are needed. Uniform random operands give
products of zero mean and RMS about $(2^{8}/\sqrt{12})^2 \approx 5.5\times10^3$; a random walk needs
on the order of $(524288/5500)^2\approx 9\times10^3$ steps to drift that far — while a 3% `clr`
probability resets the walk every ~33 cycles. A **coverage-directed** phase (no clears, operands
near −128 × −128, then −128 × 127) closes both wrap bins within 200 cycles:

![coverage closure](../assets/week04/coverage_closure.png)

### 3.3 Bug injection (mutation) as a test of the testbench

How do you know the testbench can fail? Inject bugs and check it catches them. The lab ships three
plausible mutants of `mac8` — the kinds of mistakes people and LLMs actually make:

| mutant | bug | first mismatch (random-only, seed 1) | caught by |
|---|---|---|---|
| `BUG_SEXT` | product zero-extended into the accumulator | cycle 1 | directed tests, random, formal P4 |
| `BUG_PRIO` | `en` tested before `clr` | cycle 5 | directed test "clr beats en", random (bin clr=1,en=1), formal P1 |
| `BUG_FWD`  | operand forwarding gated by `en` | cycle 9 | scoreboard on `a_out`/`b_out`, formal P2 |

`BUG_FWD` is instructive: none of the *directed* known-answer tests fails, because they only check
`acc`. The scoreboard catches it because it compares *every* output every cycle. Systematic mutation
testing (many automatically generated mutants, "mutation score") is the rigorous version of this idea.

## 4. Assertions

### 4.1 Immediate vs concurrent

An **immediate assertion** is a procedural check evaluated when execution reaches it:

```systemverilog
always @(posedge clk) if (rst_n && clr_q) assert (acc == 0) else $error("clear failed");
```

A **concurrent assertion** describes behaviour over clock cycles and is evaluated by the
simulator/formal tool on every clock tick:

```systemverilog
property p_clr;  @(posedge clk) disable iff (!rst_n)  clr |=> (acc == 0);  endproperty
a_clr: assert property (p_clr);
```

### 4.2 SVA vocabulary in one table

| construct | meaning |
|---|---|
| `a \|-> b` | overlapping implication: if `a` this cycle then `b` this cycle |
| `a \|=> b` | non-overlapping: if `a` this cycle then `b` next cycle (same as `a \|-> ##1 b`) |
| `##n`, `##[m:n]` | delay of exactly n, or between m and n, cycles |
| `s[*n]`, `s[*m:n]` | consecutive repetition |
| `$past(x, n)`, `$stable(x)`, `$rose(x)`, `$fell(x)` | sampled-value functions |
| `disable iff (cond)` | abort the check while `cond` (typically reset) |
| `assume property`, `cover property` | constrain inputs (formal) / ask for a witness trace |

Example — a request must be acknowledged within 1 to 4 cycles and stay high until it is:

```systemverilog
assert property (@(posedge clk) disable iff (!rst_n)
                 $rose(req) |-> req[*1:4] ##0 ack);
```

The `mac8` properties we prove in the lab, written in full SVA:

```systemverilog
P1: clr             |=> acc == 0;
P2: 1               |=> a_out == $past(a) && b_out == $past(b);
P3: !clr && !en     |=> $stable(acc);
P4: !clr &&  en     |=> acc == $past(acc) + 20'(signed'($past(a) * $past(b)));
P5: !rst_n          |-> acc == 0 && a_out == 0 && b_out == 0;
```

!!! warning "Tool support (what actually works in our environment)"
    Icarus Verilog 10.3 rejects immediate `assert` ("sorry: not implemented") and concurrent
    assertions (syntax error). Open-source Yosys 0.38 with `read_verilog -formal` accepts immediate
    `assert`/`assume` inside clocked `always` blocks plus `$past`, `$stable`, `$rose`, `$fell`, and a
    limited subset of `assert property`; full SVA sequences need a commercial front end (Verific in
    Tabby CAD, or Jasper/VC Formal/Questa Formal). The lab therefore writes each property in the
    hand-expanded form — `always @(posedge clk) if (past_valid && $past(clr)) assert (acc == 0);` —
    which is exactly what the SVA `|=>` means, with an explicit `past_valid` guard replacing
    `disable iff` on the first cycle.

## 5. Formal property checking

### 5.1 The model

Synthesis-like elaboration turns RTL into a transition system: a state vector $s$ (all registers),
an initial-state predicate $I(s)$ (here: reset values), a transition relation $T(s, x, s')$ (the
combinational logic for inputs $x$) and a property $P(s)$ (the conjunction of the asserts). The tool
bit-blasts all of it into propositional logic and calls a SAT solver.

### 5.2 Bounded model checking (BMC)

Unroll $k$ steps and ask the solver for a violating trace:

$$
I(s_0)\;\wedge\;\bigwedge_{i=0}^{k-1} T(s_i, x_i, s_{i+1})\;\wedge\;\bigvee_{i=0}^{k}\neg P(s_i)
\quad\text{satisfiable?}
$$

SAT ⇒ a concrete counterexample of length ≤ k (Yosys prints it as a table and can dump a VCD).
UNSAT ⇒ no bug within $k$ cycles of reset — *not* a proof for longer traces. BMC is the formal
analogue of a simulation that tries every input sequence up to depth $k$ at once (Biere et al., 1999).

### 5.3 k-induction

To prove $P$ for all depths, add an inductive step (Sheeran, Singh and Stålmarck, 2000):

$$
\text{base: BMC up to } k \text{ is UNSAT};\qquad
\text{step: } \bigwedge_{i=0}^{k-1}\big(P(s_i)\wedge T(s_i,x_i,s_{i+1})\big)\wedge\neg P(s_k)\ \text{UNSAT}.
$$

The step starts from an *arbitrary* state, not from reset. If $k$ consecutive good states always
lead to a good state, $P$ holds forever. When the step fails although the design is correct, the
solver has found an **unreachable** good-looking state that leads to a violation — a
*counterexample to induction*. The fix is either a larger $k$ or a strengthening invariant
(another assert that rules out the unreachable state).

In the lab every `mac8` property is proven with induction length $k=2$ (P5 with $k=1$). Why 2?
Our wrapper has a helper register `past_valid` and the `$past` registers; with $k=1$ the step may
start in a state where `past_valid=1` but the `$past` registers hold values that no real previous
cycle produced. Two consecutive constrained steps pin them down. Each proof takes 0.2–2 s. For the mutants, the base case fails at depth 3 and Yosys returns the counterexample trace,
e.g. for `BUG_PRIO`: cycle 1 `clr=1, en=1` → cycle 2 `acc ≠ 0`.

`sat -tempinduct -prove-asserts -set-init-zero` is the Yosys incantation; `async2sync` first
converts the asynchronous reset into a synchronous model so the transition relation is clocked.

### 5.4 Equivalence checking

Equivalence checking asks whether two designs compute the same outputs. For combinational logic
build a **miter**: feed both with the same inputs, XOR corresponding outputs, OR the XORs, and ask
SAT whether the result can be 1. UNSAT ⇒ equivalent; SAT ⇒ a distinguishing input.

$$
\exists x:\; \bigvee_j \big(f_j(x) \oplus g_j(x)\big) = 1\;?
$$

Industrial **logical equivalence checking** (LEC; Cadence Conformal, Synopsys Formality) runs
after synthesis, after every netlist ECO and after scan insertion. Sequential designs are handled
by matching registers ("key points") between the two designs, which reduces the problem to many
small combinational checks; retiming breaks that matching and needs sequential equivalence.

In the lab we compare a behavioural `a * b` with a hand-written radix-4 Booth multiplier (four
recoded digits $d_i\in\{-2,\dots,2\}$, $p=\sum_i d_i\, a\, 4^i$):

| method | result | time |
|---|---|---|
| exhaustive simulation, $2^{16}$ input pairs | 0 mismatches | < 1 s |
| Yosys `equiv_make` + `equiv_simple` + `equiv_induct` | 16/16 output bits proven | 11–19 s |
| Yosys `miter -equiv` + `sat -prove trigger 0` | UNSAT (equivalent) | 40–72 s |
| same, with the injected Booth bug | counterexample $a=1, b=-2$: $-2$ vs $-1$ | 0.2–0.3 s |

Two lessons. First, for an 8×8 function simulation is exhaustive and *faster* than SAT — formal
earns its keep when the input space is too large to enumerate (a 32×32 multiplier has $2^{64}$
input pairs). Second, multipliers are notoriously hard for SAT and BDD engines (Bryant showed in
1991 that BDDs for multiplication grow exponentially for every variable order); `equiv_simple`
wins over the monolithic miter because it proves each output bit separately with a smaller cone.
Finding a bug is easy for SAT (0.2 s); proving its absence is the hard direction.

## 6. Common pitfalls

- **Incomplete sensitivity lists / latches.** `always @(a)` that also reads `b` simulates wrong
  and synthesizes differently. Use `always @*` or `always_comb`, and default every output.
- **Testbench races.** Driving DUT inputs with blocking assignments on the same edge the DUT samples
  them. Drive on the opposite edge or with `<=`.
- **The reference model copies the RTL.** A model derived from the implementation repeats its bugs.
  Write it from the spec, in a different style.
- **Checking only some outputs.** `BUG_FWD` passes every directed `acc` check.
- **Random without coverage.** "2,000 random cycles passed" said nothing about overflow.
- **Vacuous assertions.** `a |-> b` is trivially true if `a` never happens. Add `cover` properties
  (or coverage bins) for antecedents.
- **Over-constraining formal.** An `assume` that is too strong (e.g. `assume(!clr)`) can make every
  assert pass. Review assumptions as carefully as the design.
- **Trusting BMC depth as a proof.** "No counterexample up to 20 cycles" is not a proof; a 20-bit
  counter can need $2^{20}$ cycles to reach the bug. Use induction or say "bounded".
- **X-optimism.** In simulation `if (x_value)` takes the else branch; hardware does not. Reset or
  initialise everything that matters and check for `x` in the scoreboard (`!==`).

## 7. Connection to the agentic half

- The Week 11 spec-to-RTL agent writes RTL and repairs it from tool feedback. The oracles it is
  graded against are exactly this week's: the scoreboard testbench (first mismatch, cycle,
  inputs), the coverage report, and the property proof with its counterexample trace. Structured,
  compact failure messages (one `MISMATCH` line, one cex table) are what make a 4B local model
  able to act on them; that is why our testbench prints machine-parsable lines.
- LLMs are good at drafting assertions from English ("clear has priority over enable" → P1), and
  formal tools are good at telling you if the assertion is wrong. Pairing them is an active research
  area (assertion generation, counterexample-guided repair).
- **Reward hacking:** an agent graded only by "tests pass" can weaken the testbench, delete
  assertions or add assumptions. Governance (Week 8) makes the verification collateral read-only to
  the agent and re-runs mutation tests: if a mutant passes, the oracle has been compromised.
- Equivalence checking is how an agent's "optimised" RTL (Week 12) is accepted: the optimisation
  must be proven equivalent to the golden model, not merely pass the same random tests.

## Key references

- D. M. Harris and S. L. Harris, *Digital Design and Computer Architecture*, 2nd ed., Morgan
  Kaufmann, 2012 — HDL idioms, FSMs.
- N. H. E. Weste and D. M. Harris, *CMOS VLSI Design: A Circuits and Systems Perspective*, 4th ed.,
  Addison-Wesley, 2011 — synchronizers, metastability, memories.
- C. E. Cummings, "Nonblocking Assignments in Verilog Synthesis, Coding Styles That Kill!", SNUG
  San Jose, 2000.
- C. E. Cummings, "Clock Domain Crossing (CDC) Design & Verification Techniques Using
  SystemVerilog", SNUG Boston, 2008.
- IEEE Std 1800-2017, *SystemVerilog — Unified Hardware Design, Specification, and Verification
  Language* (assertions: clause 16; scheduling: clause 4).
- C. Spear and G. Tumbush, *SystemVerilog for Verification*, 3rd ed., Springer, 2012.
- A. Biere, A. Cimatti, E. Clarke and Y. Zhu, "Symbolic Model Checking without BDDs", TACAS 1999.
- M. Sheeran, S. Singh and G. Stålmarck, "Checking Safety Properties Using Induction and a
  SAT-Solver", FMCAD 2000.
- R. E. Bryant, "On the Complexity of VLSI Implementations and Graph Representations of Boolean
  Functions with Application to Integer Multiplication", *IEEE Trans. Computers*, 40(2), 1991.
- Yosys manual (commands `sat`, `equiv_*`, `miter`, `async2sync`, `chformal`), YosysHQ.

## Review questions

1. Rewrite `always @* if (sel) y = a; else if (alt) y = b;` so that it cannot infer a latch, and
   explain what hardware the original infers.
2. Two clocked `always` blocks use blocking assignments: `always @(posedge clk) a = b;` and
   `always @(posedge clk) b = a;`. What do simulation and synthesis produce, and why do they differ?
3. Using the MTBF formula, how much extra resolution time $t_r$ is needed to improve MTBF by a
   factor of $10^6$ if $\tau = 25$ ps? What does that mean for a 1 GHz design?
4. The mac8 testbench reaches 10/12 bins with random stimulus. Propose two different changes to the
   *constraints* (not a directed sequence) that would hit the wrap bins, and estimate how many
   cycles each would need.
5. P3 (`!clr && !en |=> $stable(acc)`) is proven with $k=2$. Give an example of a correct design
   and a property for which 1-induction fails, and the strengthening invariant that fixes it.
6. Why is finding the Booth-multiplier bug more than 100× faster than proving the correct Booth multiplier
   equivalent? Would random simulation have found the bug quickly? Estimate the fraction of input
   pairs that expose it.
