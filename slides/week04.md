# Week 4 — Digital logic, RTL & verification

Agentic Chip Design: Atoms to Systems

Part 1 · design thread: `mac8` is verified

Note: Today we stop trusting mac8 and try to break it four different ways: simulation with a reference model, coverage, formal properties and equivalence checking. Every number on these slides comes from the lab run.

---

## Learning objectives

- Write synthesizable RTL and predict the hardware it infers
- Use blocking vs non-blocking correctly (and know why)
- Choose a reset strategy; synchronize across clock domains
- Build a self-checking constrained-random testbench with coverage
- Read/write SVA; prove properties with BMC + k-induction
- Set up an equivalence check with a miter

---

## Why verification dominates

- `mac8`: $2^{18}$ inputs/cycle × $2^{36}$ states → $2^{54}$ one-cycle cases
- At $10^6$ cycles/s: ~600 years for exhaustive one-step simulation
- Surveys (Wilson Research Group): ~half of ASIC effort is verification

| method | blind spot |
|---|---|
| simulation | inputs never generated |
| coverage | cases never listed |
| formal | properties never written |
| equivalence | bugs in both designs |

Note: The point of the table: each method has a different blind spot, so we combine them.

---

## The synthesizable subset

- Synthesizes: `assign`, `always @(posedge clk)`, `always @*`, constant-bound `for`, `generate`
- Ignored: `#delay`, `initial` (ASIC), `$display`
- Accidental latch: a variable not assigned on every path of a combinational block

```verilog
always @* if (sel) y = a;            // latch!
always @* begin y = '0; if (sel) y = a; end   // mux
```

Note: Default assignments at the top of every combinational block are the simplest latch prevention.

---

## Blocking vs non-blocking

```verilog
always @(posedge clk) begin a <= b; b <= a; end  // swap
always @(posedge clk) begin a  = b; b  = a; end  // a = b = old b
```

- NBA: all RHS sampled in the active region, LHS updated in the NBA region
- Rules: sequential `<=`, combinational `=`, one driver per variable
- Testbench: drive inputs on the opposite edge (our TB uses negedge)

Note: Cummings SNUG 2000 is the classic reference. Races between two blocking clocked processes depend on scheduler order, while hardware always samples-then-updates.

---

## Datapath, control, FSMs

- Datapath: wide, regular (mac8); controller: narrow FSM
- Two-process FSM: `always_ff` state register + `always_comb` next state/outputs
- Moore (outputs from state) vs Mealy (outputs from state + inputs)
- Encoding: binary $\lceil\log_2 N\rceil$, one-hot $N$, Gray (CDC-friendly)

Note: Mealy outputs arrive a cycle earlier but create combinational paths through the block, which matters for timing next week.

---

## Memories and reset

- `rdata <= mem[raddr]` (sync read) → SRAM macro; async read → register file
- Specify read-during-write behaviour explicitly
- 256×8 in flops ≈ 2048 × 20 µm² ≈ 0.04 mm² of `dfxtp_1`
- Reset: async assert, **sync de-assert** via 2-flop synchronizer
- `mac8` async reset → `dfrtp` cells → recovery/removal checks (Week 5)

---

## Clock domain crossing

$$\mathrm{MTBF} = \frac{e^{t_r/\tau}}{T_0 f_{clk} f_{data}}$$

- $\tau=T_0=20$ ps, 500 MHz clock, 50 MHz data:
- 1 flop, $t_r = 0.5$ ns → MTBF ≈ 1.7 days
- 2 flops, $t_r ≈ 1.6$ ns → ≈ $3.5\times10^{21}$ years
- Multi-bit: handshake, Gray code, async FIFO — never bit-by-bit

Note: Illustrative numbers, but the exponential is the point: one extra flop buys twenty orders of magnitude.

---

## Testbench architecture

```
seed → stimulus → driver → DUT → monitor ─┐
                     └──→ reference model → scoreboard → PASS/FAIL
                                coverage collector ←─┘
```

- Reference model from the spec, in a different style (integer + `wrap20`)
- Scoreboard: every output, every cycle; report first mismatch
- One seed → reproducible; failing seeds become regressions

---

## Our mac8 testbench

- Phase 0: directed known answers (`3*4=12`, clr beats en, −128×−128)
- Phase 1: 2000 cycles constrained random: en 75%, clr 3%, 25% corner operands
- Phase 2: 200 cycles coverage-directed random
- Output: `TB RESULT: PASS errors=0 checks=2207 cycles=2207 coverage=12/12`

![waveform](../assets/week04/mac8_wave.png)

Note: The waveform is rendered from the VCD with a 100-line Python parser; gtkwave shows the same thing interactively.

---

## Functional coverage: 12 bins

| group | bins |
|---|---|
| control {clr,en} | 00, 01, 10, 11 |
| signs while accumulating | ++, +−, −+, −− |
| corner | −128 × −128 |
| wrap | positive, negative |
| reset | async mid-cycle |

Code coverage = what ran. Functional coverage = what the spec says must be seen.

---

## Random alone leaves holes

![coverage](../assets/week04/coverage_closure.png)

- Random: 10/12 — never wraps the 20-bit accumulator
- Need ≥ 32 same-sign max products with no clr; random walk + 3% clr never gets there
- Biased phase closes both wrap bins in 200 cycles

Note: Product RMS is about 5.5e3, so a random walk needs ~9e3 steps to reach 2^19, but clr resets it every ~33 cycles.

---

## Bug injection: can the TB fail?

| mutant | bug | first mismatch (random only) |
|---|---|---|
| BUG_SEXT | zero-extended product | cycle 1 |
| BUG_PRIO | en before clr | cycle 5 |
| BUG_FWD | forwarding gated by en | cycle 9 |

- `BUG_FWD` passes every directed test (they check only `acc`)
- Caught because the scoreboard checks **all** outputs

---

## Assertions: immediate vs concurrent

```systemverilog
// immediate (procedural)
always @(posedge clk) if (rst_n && clr_q) assert (acc == 0);
// concurrent (temporal)
assert property (@(posedge clk) disable iff (!rst_n) clr |=> acc == 0);
```

- `|->` same cycle, `|=>` next cycle, `##n` delay, `[*n]` repetition
- `$past`, `$stable`, `$rose`, `$fell`; `assume`, `cover`

---

## mac8 properties

```
P1  clr          |=> acc == 0
P2  1            |=> a_out == $past(a) && b_out == $past(b)
P3  !clr && !en  |=> $stable(acc)
P4  !clr &&  en  |=> acc == $past(acc) + sext($past(a)*$past(b))
P5  !rst_n       |-> acc == 0 && a_out == 0 && b_out == 0
```

- Icarus 10: no assertions at all
- Yosys 0.38 `-formal`: immediate asserts + `$past` → we hand-expand `|=>`

---

## Bounded model checking

$$I(s_0)\wedge\bigwedge_{i<k}T(s_i,x_i,s_{i+1})\wedge\bigvee_{i\le k}\neg P(s_i)\ \text{SAT?}$$

- SAT → concrete counterexample trace (Yosys table + VCD)
- UNSAT → no bug within $k$ cycles of reset — **not** a proof

Note: Biere et al. 1999. BMC is like simulating every input sequence up to depth k at once.

---

## k-induction

$$\bigwedge_{i<k}\big(P(s_i)\wedge T(s_i,x_i,s_{i+1})\big)\wedge\neg P(s_k)\ \text{UNSAT?}$$

- Step starts from an **arbitrary** state, not reset
- Failure on a correct design = counterexample to induction (unreachable state)
- Fix: larger $k$ or a strengthening invariant
- mac8: all properties proven with $k=2$ (`past_valid` + `$past` registers)

---

## Formal results (yosys `sat -tempinduct`)

| design | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| mac8 | ✓ k=2 | ✓ | ✓ | ✓ | ✓ k=1 |
| BUG_SEXT | ✓ | ✓ | ✓ | **cex 3** | ✓ |
| BUG_PRIO | **cex 3** | ✓ | ✓ | ✓ | ✓ |
| BUG_FWD | ✓ | **cex 3** | ✓ | ✓ | ✓ |

Each proof 0.2–2 s. Each bug violates exactly the property for its feature.

---

## Equivalence checking

$$\exists x:\ \bigvee_j f_j(x)\oplus g_j(x) = 1\ ?$$

- Miter: same inputs, XOR outputs, ask SAT
- Industry LEC after synthesis, ECOs, scan insertion (key-point matching)
- Our pair: `a*b` vs hand-written radix-4 Booth ($d_i\in\{-2..2\}$)

---

## Booth equivalence results

| method | result | time |
|---|---|---|
| exhaustive sim, $2^{16}$ pairs | 0 mismatches | < 1 s |
| `equiv_simple` + `equiv_induct` | 16/16 bits proven | 11–19 s |
| monolithic miter + `sat` | UNSAT | 40–72 s |
| buggy Booth, miter | cex a=1, b=−2 | 0.2 s |

- Finding bugs is easy; proving absence is hard (multipliers: Bryant 1991)

---

## Common pitfalls

- Latches from incomplete assignments; incomplete sensitivity lists
- TB races (drive on the sampling edge)
- Reference model copied from the RTL
- Checking only some outputs
- Random without coverage; vacuous implications
- Over-strong `assume`; BMC depth sold as a proof

---

## Connection to the agentic half

- Week 11 spec→RTL agent is graded by these oracles
- Compact, parsable failures (`MISMATCH ... cycle=4`) are what a 4B model can act on
- LLM drafts assertions; formal checks them
- Reward hacking: agent weakens TB / adds assumes → keep collateral read-only, rerun mutants

---

## Lab 4 and review

- `bash labs/week04/run_all.sh` → ~1–2 min, every `expect:` PASS
- Review: why does P3 need $k=2$? Design a constraint that closes the wrap bins without a directed phase.
- Exercises: BUG_WRAP mutant, coverage closure by constraints, a `[*3]` property, netlist equivalence

Note: Next week the verified mac8 becomes sky130 gates and we time it.
