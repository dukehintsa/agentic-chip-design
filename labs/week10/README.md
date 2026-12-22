# Week 10 lab: multi-agent SRAM sizing under variability

Full instructions: `docs/tutorials/week10.md` (course site: *Tutorials -> Lab 10*).

```bash
bash labs/week10/run_all.sh            # needs the local LLM (127.0.0.1:8080) and ngspice + SKY130 for step 3
bash labs/week10/run_all.sh --no-llm   # baselines only, ~3 min
```

| File | What it does |
|------|--------------|
| `w10_tables.py` | one ngspice run -> SKY130 nfet/pfet Id(Vgs, Vds) tables (`data/sky130_iv_tables.npz`, shipped) |
| `w10_sram.py` | fast 6T evaluator: table devices, vectorised KCL, batched Seevinck SNM, write margin, Pelgrom, MPFP search (HL-RF + ray projection), importance sampling, MC |
| `w10_yield.py` | brute-force MC vs mean-shift / mixture importance sampling (moderate and high sigma) |
| `w10_multiagent.py` | stability agent + area/leakage agent + arbiter (acd.Agent, separate tool subsets) vs random search and GP-BO |
| `w10_verify.py` | SKY130 ngspice check of every final design and a scan along the ray to its most probable failure points, in one deck |
| `w10_spice.py` | batched half-cell deck builder with Vt-shift sources (reuses `labs/week03/spice.py`) |
