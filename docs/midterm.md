# Midterm milestone (Week 7): manual atom-to-GDSII mini-flow

**Goal.** Show that you can carry information *upward* through every layer of Part 1 by hand, with each step justified, before you hand the flow to agents in Part 2.

## Required chain

```text
DFT (W1)  ──►  device electrostatics / TCAD (W2)  ──►  compact model fit (W3)
   Eg, m*, ε          Id–Vg, Cgg, Vt, SS, DIBL          VS-model parameters, fit error
                                                         │
SKY130 cell characterization (W3) ◄──────────────────────┘ (compare your device vs. SKY130)
   NLDM delay table, 2 corners
          │
RTL + verification (W4) ──► synthesis + STA (W5) ──► place & route + DRC/LVS (W6) ──► DTCO (W7)
   mac8 passes TB + formal     area, WNS, power           GDS, post-route WNS           energy/op of an N×N
                                                                                        systolic array
```

The Week 7 lab script `labs/week07/midterm_flow.py` chains the course reference implementations. **Your submission must change at least two "knobs" at different layers and explain how the change propagates.** Example knobs:

- the effective mass or band gap entering W2
- the nanosheet thickness
- a supply-voltage corner
- the clock period
- core utilization

## Deliverables

1. A 6–8 page report (PDF) with one section per layer. Each section gives the inputs, the method, the key numbers with units, and one figure.
2. A table propagating your two knob changes from the layer where they enter to system energy per MAC and throughput.
3. The repository state (tag `midterm`) and a `results.json` produced by the flow.

## Rubric (20 points)

| Points | Criterion |
|---|---|
| 4 | Physics layers (W1–W3): correct extraction, honest discussion of model error (for example, the PBE band gap) |
| 4 | Digital layers (W4–W6): verification evidence, timing met or explained, DRC/LVS status |
| 4 | Cross-layer propagation of the two knobs, with quantitative sensitivities |
| 4 | System view (W7): energy/op, throughput, a bottleneck analysis |
| 4 | Report quality, reproducibility, figures |
