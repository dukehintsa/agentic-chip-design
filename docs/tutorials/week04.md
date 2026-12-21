# Lab 4 — Verifying `mac8`: testbench, coverage, bug injection, formal and equivalence

!!! info "Goal"
    Build confidence that the course's running design `labs/common/rtl/mac8.v` is correct, using
    four independent techniques, and prove to yourself that each one can actually *fail*:

    1. a self-checking constrained-random testbench with a reference model and functional coverage;
    2. bug injection: three mutants the testbench must catch;
    3. formal property checking (BMC + k-induction) with Yosys `sat`;
    4. a combinational equivalence check between two multiplier implementations.

    **Time:** 2.5–3 h · **Lecture:** [Week 4 notes](../lectures/week04.md) ·
    **Runtime of the full script:** 65–110 s on a laptop CPU (most of it is one SAT proof).

## Prerequisites

- Course environment activated (see [Setup](../setup.md)): `iverilog` ≥ 10 with `-g2012`, `vvp`,
  `yosys` ≥ 0.38, Python 3 with matplotlib. Optional: `gtkwave` for viewing waveforms.
- No network access and no LLM are needed for this lab.
- Read `labs/common/rtl/mac8.v` (35 lines). Its specification, which everything below checks:

    ```
    acc   <= clr ? 0 : (en ? acc + a*b : acc)     (signed, 20-bit, wraps modulo 2^20)
    a_out <= a;  b_out <= b                       (every cycle: systolic forwarding)
    rst_n = 0  => acc = a_out = b_out = 0         (asynchronous)
    ```

```bash
cd agentic-chip-design
iverilog -V 2>&1 | head -1      # Icarus Verilog version 10.3 (stable) or newer
yosys -V                        # Yosys 0.38 or newer
```

## Step 0 — run everything once

```bash
bash labs/week04/run_all.sh          # add --quick to skip the 40-70 s SAT-miter proof
```

The script ends with `[done] ... overall PASS`. Every `expect:` line must say `PASS`; the exit code
is non-zero otherwise. The rest of this page walks through what each step does so you can run the
pieces by hand.

## Step 1 — the testbench

The testbench `labs/week04/tb/tb_mac8.v` has five parts. Skim it now:

??? example "labs/week04/tb/tb_mac8.v (click to expand)"
    ```verilog
    --8<-- "labs/week04/tb/tb_mac8.v"
    ```

1. **Reference model** — written from the spec with Verilog `integer` arithmetic and an explicit
   modulo-$2^{20}$ wrap (`wrap20`), deliberately *not* reusing the RTL's sign-extension idiom.
2. **Scoreboard** — `check_outputs` compares `acc`, `a_out` and `b_out` with the model on every
   falling edge and prints the first 8 mismatches with time, cycle and inputs.
3. **Coverage** — 12 bins counted in plain integers (Icarus 10 has no covergroups).
4. **Stimulus** — inputs change on the falling edge so the DUT samples stable values on the
   rising edge (no races). Three phases: directed known-answer tests; 2,000 cycles of constrained
   random (`en` 75%, `clr` 3%, operands 25% from {−128, −1, 0, 1, 127}); 200 cycles of
   coverage-directed random.
5. **Determinism** — all randomness comes from `$random(seed)`; `+seed=N` selects the sequence.

Compile and run it by hand:

```bash
mkdir -p runs/week04/manual && cd runs/week04/manual
iverilog -g2012 -o tb.vvp ../../../labs/week04/tb/tb_mac8.v ../../../labs/common/rtl/mac8.v
vvp -n tb.vvp +seed=1 +vcd=tb_mac8.vcd | grep -v COVTRACE
```

Expected output (observed):

```text
tb_mac8: seed=1 nrand=2000 nbias=200
DIRECTED ok   3*4: acc=12
DIRECTED ok   12 + (-5*7): acc=-23
DIRECTED ok   en=0 holds: acc=-23
DIRECTED ok   clr beats en: acc=0
DIRECTED ok   -128*-128: acc=16384
DIRECTED ok   16384 + 127*-128: acc=128
DIRECTED ok   async reset clears outputs
COVERAGE phase=directed cycle=6 bins_hit=9/12
...
COVERAGE phase=random cycle=2006 bins_hit=10/12
...
COV wrap positive 0
COV wrap negative 0
...
COVERAGE phase=biased cycle=2207 bins_hit=12/12
COV ctrl clr=0,en=0 478
COV ctrl clr=0,en=1 1679
COV ctrl clr=1,en=0 10
COV ctrl clr=1,en=1 46
COV sign a+,b+ 305
COV sign a+,b- 347
COV sign a-,b+ 436
COV sign a-,b- 437
COV corner -128*-128 14
COV wrap positive 2
COV wrap negative 2
COV reset mid-run 1
TB RESULT: PASS errors=0 checks=2207 cycles=2207 coverage=12/12 seed=1 first_error_cycle=-1
```

!!! success "Checkpoint 1"
    `TB RESULT: PASS` with 2,207 checks and 12/12 bins. Note that the **random phase alone stops at
    10/12**: the two accumulator-wrap bins are never hit. The lecture (§3.2) explains why a random
    walk with 3% clears essentially never reaches $\pm 2^{19}$; the biased phase hits each wrap bin
    twice in 200 cycles. Try seeds 2, 3 and 42 — the script does, and all pass with 12/12.

![coverage closure](../assets/week04/coverage_closure.png)

## Step 2 — look at the waveform

The testbench dumps every signal to a VCD file.

```bash
gtkwave tb_mac8.vcd &      # if installed: add tb_mac8 -> clk, en, clr, a, b, acc; set acc to "Signed Decimal"
```

Without a GUI, `labs/week04/vcd.py` parses the VCD and draws the waveform with matplotlib (the
script does this in step 5):

```python
import sys; sys.path.insert(0, "labs/week04")
from vcd import read_vcd, plot_waves
order = ["clk", "rst_n", "en", "clr", "a", "b", "a_out", "acc"]
raw = read_vcd("runs/week04/tb_mac8.vcd", order)
plot_waves({k: raw[k] for k in order}, "wave.png", t_end=200_000,
           signed={"a": 8, "b": 8, "a_out": 8, "acc": 20})
```

![mac8 waveform](../assets/week04/mac8_wave.png)

!!! success "Checkpoint 2"
    Read the directed phase off the picture: at 35 ns `acc` becomes 12 (3×4 sampled at the 35 ns
    edge), at 55 ns −23, at 95 ns `clr` and `en` are both high and `acc` goes to 0 at the next edge,
    at 125 ns 16384, and at ≈142 ns `rst_n` drops *between* clock edges and `acc`, `a_out` clear
    immediately (asynchronous reset). `a_out` always shows the previous cycle's `a`.

## Step 3 — bug injection

`labs/week04/rtl/mac8_buggy.v` contains three mutants behind `` `ifdef``s:

| define | bug |
|---|---|
| `BUG_SEXT` | `{4'b0000, prod}` instead of `{{4{prod[15]}}, prod}` |
| `BUG_PRIO` | `if (en) ... else if (clr)` — clear loses priority |
| `BUG_FWD` | `a_out`/`b_out` only update when `en=1` |

```bash
for B in SEXT PRIO FWD; do
  iverilog -g2012 -DBUG_$B -o bug.vvp ../../../labs/week04/tb/tb_mac8.v ../../../labs/week04/rtl/mac8_buggy.v
  vvp -n bug.vvp +vcd=bug.vcd | grep -E "DIRECTED FAIL|RESULT" | head -4
done
```

Observed (from `run_all.sh`, which also runs each mutant with `+nodirected` to see what random
stimulus alone finds):

```text
BUG_SEXT: FAIL (2001 mismatching cycles); directed tests failing: ['12 + (-5*7)', 'en=0 holds', '16384 + 127*-128']; random-only first mismatch at cycle 1
  e.g. MISMATCH t=70000 cycle=2 acc=65513 (exp -23) a_out=-5 (exp -5) b_out=7 (exp 7) | last inputs en=0 clr=0 a=-5 b=7
BUG_PRIO: FAIL (1685 mismatching cycles); directed tests failing: ['clr beats en', '-128*-128', '16384 + 127*-128']; random-only first mismatch at cycle 5
BUG_FWD: FAIL (482 mismatching cycles); directed tests failing: []; random-only first mismatch at cycle 9
```

!!! success "Checkpoint 3"
    All three mutants fail. Explain `acc=65513` for `BUG_SEXT`: $-35$ as a 16-bit product is
    `0xFFDD`; zero-extended it adds $+65{,}501$ instead of $-35$, and $12 + 65501 = 65513$.
    `BUG_FWD` is caught *only* by the scoreboard (no directed test checks `a_out`) — the reason
    the scoreboard compares every output every cycle.

## Step 4 — formal property checking with Yosys

The property wrapper instantiates `mac8` and states P1–P5 (lecture §4.2) as immediate assertions
with `$past`, the subset open-source Yosys supports:

```systemverilog
--8<-- "labs/week04/formal/mac8_props.sv"
```

Prove all properties at once:

```bash
cat > prove.ys <<'EOF'
read_verilog -formal ../../../labs/common/rtl/mac8.v
read_verilog -formal -sv ../../../labs/week04/formal/mac8_props.sv
prep -top mac8_props
async2sync                 # model the async reset as synchronous for the SAT engine
flatten
sat -tempinduct -prove-asserts -set-init-zero -maxsteps 12 -verify -show-inputs -dump_vcd cex.vcd
EOF
yosys -q -l prove.log prove.ys; echo "exit=$?"; grep -E "induction|SUCCESS|FAIL" prove.log
```

Expected:

```text
exit=0
** Trying induction with length 1 **
Base case for induction length 1 proven.
Induction step failed. Incrementing induction length.
** Trying induction with length 2 **
Base case for induction length 2 proven.
Induction step proven: SUCCESS!
```

Now prove property by property, on the good design and the mutants. `chformal -assert -remove
t:$check mac8_props/p1_clr %d` deletes every assertion except `p1_clr` (assumptions are kept);
the script does this for each of the 20 combinations:

```text
mac8      p1_clr=PROVEN(k=2)  p2_fwd=PROVEN(k=2)  p3_hold=PROVEN(k=2)  p4_acc=PROVEN(k=2)  p5_rst=PROVEN(k=1)
BUG_SEXT  p1_clr=PROVEN(k=2)  p2_fwd=PROVEN(k=2)  p3_hold=PROVEN(k=2)  p4_acc=FAIL(cex 3 cyc)  p5_rst=PROVEN(k=1)
BUG_PRIO  p1_clr=FAIL(cex 3 cyc)  p2_fwd=PROVEN(k=2)  p3_hold=PROVEN(k=2)  p4_acc=PROVEN(k=2)  p5_rst=PROVEN(k=1)
BUG_FWD   p1_clr=PROVEN(k=2)  p2_fwd=FAIL(cex 3 cyc)  p3_hold=PROVEN(k=2)  p4_acc=PROVEN(k=2)  p5_rst=PROVEN(k=1)
```

!!! success "Checkpoint 4"
    The diagonal is exactly where it should be: each mutant violates exactly the property that
    describes the feature it breaks, and nothing else. Open the counterexample for `BUG_PRIO`
    (`runs/week04/formal/BUG_PRIO_p1_clr.log`): the solver chose `clr=1, en=1` in step 1 — the
    same corner the coverage bin `clr=1,en=1` exists for. Each proof takes 0.2–2 s.

??? question "Why does P4 fail for `BUG_PRIO`? (It doesn't — think about why.)"
    P4 only constrains cycles with `!clr && en`. The mutant behaves correctly there; it only
    misbehaves when `clr && en`, which is P1's antecedent. A property suite is only as complete as
    the antecedents it covers.

## Step 5 — combinational equivalence: behavioural vs Booth multiplier

`mul8_behav.v` is `assign p = a * b;`. `mul8_booth.v` is a hand-structured radix-4 Booth
multiplier with no `*` operator:

```verilog
--8<-- "labs/week04/rtl/mul8_booth.v"
```

Yosys' equivalence flow pairs up the outputs of the two modules and proves each bit:

```bash
cat > eq.ys <<'EOF'
read_verilog ../../../labs/week04/rtl/mul8_behav.v
read_verilog ../../../labs/week04/rtl/mul8_booth.v
prep
equiv_make mul8_behav mul8_booth equiv
hierarchy -top equiv
flatten
equiv_simple
equiv_induct
equiv_status -assert
EOF
time yosys -q -l eq.log eq.ys; grep -A2 "Found 16" eq.log | tail -2
```

Then the single-SAT-call alternative, a miter:

```bash
cat > miter.ys <<'EOF'
read_verilog ../../../labs/week04/rtl/mul8_behav.v
read_verilog -DBOOTH_BUG ../../../labs/week04/rtl/mul8_booth.v
prep
miter -equiv -flatten -make_outputs mul8_behav mul8_booth miter
hierarchy -top miter
sat -verify -prove trigger 0 -show-inputs -show-outputs miter
EOF
yosys -q -l miter.log miter.ys; grep -E "in_a|in_b|gold_p|gate_p|FAIL" miter.log
```

Observed:

```text
correct Booth: equiv_* -> {'equivalent': True, 'proven_bits': 16, 'unproven_bits': 0, 'seconds': 11.1}
               SAT miter -> {'equivalent': True, 'counterexample': None, 'seconds': 40.1}
buggy Booth:   equiv_* -> {'equivalent': False, 'proven_bits': 1, 'unproven_bits': 15, 'seconds': 1.4}
               SAT miter -> {'equivalent': False, 'counterexample': {'a': 1, 'b': -2, 'gold_p': -2, 'gate_p': -1}, 'seconds': 0.2}
```

!!! success "Checkpoint 5"
    The bug is found in 0.2 s; the *proof* of the correct design takes 11 s (bit by bit) to 40 s
    (one monolithic miter) on an idle machine — 19 s and 72 s in a second run on a loaded one.
    Yosys prints the counterexample as unsigned bit patterns (`in_b = 254` is `11111110` = −2). Check the counterexample by hand: $b=-2$ = `11111110`, so the lowest
    Booth group $\{b_1,b_0,b_{-1}\}=$ `100` must recode to $-2$; the buggy version recodes it to
    $-1$, giving $-1$ instead of $-2$.

## Step 6 — what the script writes

| file | content |
|---|---|
| `runs/week04/summary.json` | every number on this page, machine readable |
| `runs/week04/formal_matrix.md` | the property × design table |
| `runs/week04/tb_mac8.vcd` | waveform of the seed-1 run (open with GTKWave) |
| `runs/week04/formal/*.cex.vcd` | counterexample traces of the failing proofs |
| `docs/assets/week04/mac8_wave.png`, `coverage_closure.png` | figures used on this page |

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `sorry: Simple immediate assertion statements not implemented` | You passed an `assert` to Icarus 10. Assertions go in `formal/`, read only by Yosys. |
| `ERROR: System function \$past is only allowed in clocked blocks` | `$past` used in a continuous `assign`; move it into `always @(posedge clk)` or use a helper register (as `prod_past` does). |
| proof reports `Induction step failed` forever | Missing `past_valid` guard or a property that is true but not inductive; increase `-maxsteps` or add a strengthening assertion. |
| `TB RESULT` line missing | Simulation hit the 10 ms timeout or crashed; look at `runs/week04/sim/*.log`. |
| all mutants PASS | You compiled `mac8.v` instead of `mac8_buggy.v`, or forgot `-DBUG_...`. |
| `iverilog: command not found` | Activate the course environment (Setup page). |

!!! tip "Commercial-tool variant"
    The same testbench runs unchanged in Xcelium/VCS/Questa, where you can replace the hand-made bins
    with a `covergroup` and the expanded properties with real SVA (`assert property (clr |=> acc == 0)`),
    and prove them in JasperGold or VC Formal. See [Commercial tools](../commercial-tools.md).

## Exercises (graded)

1. **(25%) A fourth mutant.** Add `BUG_WRAP` to `mac8_buggy.v`: the accumulator *saturates* at
   $\pm(2^{19}-1)$ instead of wrapping. Which coverage bins must be hit to detect it? Run the
   testbench with `+nbias=0` and with the default — report which run catches it and why. Which of
   P1–P5 fails?
2. **(25%) Real coverage closure.** Remove the biased phase (`+nbias=0`) and instead change only
   the *constraints* of the random phase (distribution of `clr`, `en`, operands) so that both wrap
   bins are hit within 2,000 cycles for seeds 1–5. Report the constraint you chose, the cycle at
   which the last bin was hit per seed, and argue why your constraint does not hurt the other bins.
3. **(25%) A liveness-flavoured property.** Write a property "if `en=1` and `clr=0` for three
   consecutive cycles with `a=b=1`, then `acc` increased by exactly 3" in the `$past` style, prove
   it, and give the equivalent SVA using `##` / `[*3]`.
4. **(25%) Equivalence of synthesized logic.** Synthesize `mul8_booth` with `yosys -p "synth -top
   mul8_booth; abc"` and prove the resulting gate-level netlist equivalent to `mul8_behav` with
   `equiv_make`. How long does it take compared with the RTL-vs-RTL check, and why?
