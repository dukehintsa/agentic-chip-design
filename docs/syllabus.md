# Syllabus (revised)

**Agentic Chip Design: Atoms to Systems**: from first-principles density functional theory (DFT) to autonomous silicon design.

*Graduate course · 14 weeks · 3 credit hours: two 75-minute lectures and one 2-hour lab per week.*

!!! info "Revised from the original outline"
    See [What changed & why](syllabus-review.md) for a point-by-point list of changes from the original three-page outline.

## Course overview

This course bridges two paradigms in semiconductor engineering: **full-stack, physics-based chip design** and **autonomous, agentic electronic design automation (EDA)**.

**Part 1 (Weeks 1–7)** builds the physical ground truth by hand. It starts from Kohn–Sham DFT and goes through device simulation, compact modeling, RTL design and verification, synthesis, static timing, and place-and-route to GDSII.

**Part 2 (Weeks 8–14)** wraps the *same* solvers and flows in goal-driven AI agents. These agents plan, call tools, debug in closed loops, and co-optimize across layers (DTCO). They run **locally and offline**: no design data leaves the machine.

## Prerequisites

- Undergraduate semiconductor devices (pn junction, MOSFET), digital logic design, and basic computer architecture.
- Working Python (NumPy, plotting). Verilog experience helps; Week 4 reviews it.
- A laptop: Linux, macOS or Windows+WSL2, 16 GB RAM recommended, ~15 GB free disk. A GPU is optional (≥ 6 GB VRAM makes the agent labs about 5× faster).

## Learning outcomes

By the end of the course, students will be able to:

1. **Compute** band structure, band gap and effective masses of a semiconductor with DFT, and explain the band-gap problem of semi-local functionals.
2. **Simulate** nanoscale transistor electrostatics and transport, and extract V<sub>t</sub>, SS, DIBL, I<sub>on</sub>/I<sub>off</sub> and C<sub>gg</sub>.
3. **Fit** a compact model to device data and **characterize** standard cells into Liberty NLDM tables across PVT corners.
4. **Design and verify** synthesizable RTL using self-checking constrained-random testbenches, coverage, assertions and formal checks.
5. **Implement** a block from RTL to GDSII with open-source tools, and interpret timing, power, DRC and LVS reports.
6. **Relate** device and circuit choices to system energy per operation and throughput (DTCO).
7. **Build** tool-calling LLM agents that drive EDA tools through typed JSON interfaces, with deterministic reward signals, persistent memory and governance gates.
8. **Evaluate** agentic flows quantitatively (success rate, pass@k, convergence, compute per PPA gain) against non-LLM baselines.
9. **Deploy** agents on local open-weight models, and reason about IP protection, prompt injection and autonomy levels.

## Schedule

### Part 1: Pure chip design, atoms to systems (Weeks 1–7)

| Wk | Module | Core topics | Lab |
|---|---|---|---|
| 1 | [Atomic scale & materials physics (DFT)](lectures/week01.md) | Kohn–Sham DFT, XC functionals and the band-gap problem, pseudopotentials, k-points, band structure and DOS, effective mass, ε, defects; high-κ and 2-D channels; bridging to continuum models | [Si bands, gap and m\* with PySCF](tutorials/week01.md) |
| 2 | [Device physics & TCAD](lectures/week02.md) | Drift–diffusion from the BTE, ballistic/virtual-source transport, quantum confinement in FinFET/GAA/CFET, SS, DIBL, D<sub>it</sub>, RDF/LER variability, self-heating, reliability preview | [Poisson–Schrödinger + DEVSIM + nanosheet I–V](tutorials/week02.md) |
| 3 | [Compact modeling & cell characterization](lectures/week03.md) | Virtual-source and BSIM-CMG concepts, parameter extraction, Verilog-A; SPICE DC/AC/transient; inverter, NAND, 6T SRAM SNM; Liberty NLDM, LEF, PVT | [VS-model fit + SKY130 ngspice + mini-Liberty](tutorials/week03.md) |
| 4 | [Digital logic, RTL & verification](lectures/week04.md) | Synthesizable SystemVerilog/Verilog, FSMs, memories; testbenches, constrained random, scoreboards, SVA, coverage, formal and equivalence checking | [mac8 testbench, bug hunt, Yosys formal](tutorials/week04.md) |
| 5 | [Logic synthesis & STA](lectures/week05.md) | Elaboration, ABC technology mapping, SDC, sizing/buffering/retiming; setup/hold, skew, OCV, MCMM; scan/DfT primer | [Yosys + OpenSTA on SKY130](tutorials/week05.md) |
| 6 | [Physical design & signoff](lectures/week06.md) | Floorplan, PDN and IR drop, placement, CTS, routing, extraction, DRC/LVS/antenna, GDS | [OpenROAD RTL→GDSII flow](tutorials/week06.md) |
| 7 | [System-level integration & DTCO](lectures/week07.md) | Energy per op, roofline, SRAM/cache hierarchy, systolic arrays, thermal and package limits; device→system sensitivity | [Systolic-array DTCO model + **midterm mini-flow**](tutorials/week07.md) |

### Part 2: Agentic semiconductor chip design (Weeks 8–14)

| Wk | Module | Core topics | Lab |
|---|---|---|---|
| 8 | [Foundations of agentic EDA](lectures/week08.md) | Copilots vs agents, ReAct, planning, tool calling with JSON schemas, memory; wrapping EDA tools; deterministic rewards; local LLM serving; tool-output injection | [First offline EDA agent](tutorials/week08.md) |
| 9 | [Agentic materials discovery & TCAD](lectures/week09.md) | Surrogates (GPs, GNNs), Bayesian optimization, DFT/TCAD in the loop, error-bounded compact-model extraction | [BO vs LLM agent for device/compact-model loops](tutorials/week09.md) |
| 10 | [Agentic circuit sizing & macro closure](lectures/week10.md) | Multi-agent sizing, SRAM read/write assist, Monte Carlo and importance sampling for yield | [Multi-agent SRAM/inverter sizing under variability](tutorials/week10.md) · **capstone proposal due** |
| 11 | [Agentic front-end (spec → RTL → verification)](lectures/week11.md) | Generate–compile–simulate–repair loops, testbench/SVA generation, counterexample and waveform triage | [Spec→RTL self-debugging agent](tutorials/week11.md) |
| 12 | [Agentic synthesis, STA & physical closure](lectures/week12.md) | PPA tuning with BO/tree search/LLM-guided search; report-parsing diagnostic agents | [PPA closure agent on the OpenROAD flow](tutorials/week12.md) |
| 13 | [Cross-stack DTCO & multi-agent systems](lectures/week13.md) | Hierarchical planner + specialist sub-agents, design memory, Pareto fronts, governance gates, autonomy levels L1–L5 | [Hierarchical multi-agent DTCO](tutorials/week13.md) |
| 14 | [Benchmarks, security & capstone](lectures/week14.md) | pass@k, convergence, compute per PPA gain, PDK transferability; prompt injection, sandboxing, on-prem deployment, IP protection | [Benchmarking + red-teaming](tutorials/week14.md) · **capstone demo** |

## Architectural layers of an agentic flow (used throughout Part 2)

| Layer | Responsibility | Where it lives in the course code |
|---|---|---|
| Orchestration | workflow execution, policy enforcement, compute/tool access, sandboxing | `acd/agent.py`, `acd/eda.py` |
| Planning | decomposing NL specs and constraints into multi-stage plans | Week 8 planner, Week 13 hierarchical planner |
| Persistent state & memory | decisions, artifacts, Pareto fronts, failure logs | `acd/memory.py` (SQLite) |
| Governed autonomy (HITL) | approval and sign-off gates, budgets, autonomy levels | `acd/governance.py` |
| Model interoperability | local open-weight LLMs alongside GPs, BO and RL surrogates | `acd/llm.py` + scikit-learn surrogates |

## Software

Everything in the primary track is open source and runs offline after a one-time install (see [Setup](setup.md)):

- **Device and materials:** PySCF, ASE, DEVSIM
- **Circuits:** ngspice
- **RTL and logic:** Icarus Verilog, Yosys, OpenSTA
- **Physical design:** OpenROAD, Magic, Netgen, KLayout
- **PDK:** SkyWater SKY130 open PDK
- **Local LLM serving:** llama.cpp or Ollama

Commercial equivalents are listed in [Commercial tools](commercial-tools.md).

## Assessment (summary)

| Component | Weight |
|---|---|
| Weekly labs (14; lowest dropped) | 35% |
| Midterm milestone: manual atom-to-GDSII mini-flow (Week 7) | 20% |
| Capstone proposal (Week 10) | 5% |
| Final capstone: agentic multi-layer flow + verified PPA report (Week 14) | 30% |
| Reading quizzes & participation | 10% |

Details and rubrics are on the [Assessment](assessment.md) page.

## Policies

- **AI use.** Using AI assistants is allowed and expected. You are responsible for every number you report. Labs that ask for agent results must include the JSONL trace.
- **Data handling.** Do not send any NDA-covered PDK or design data to a cloud model. The course library refuses non-loopback LLM endpoints by default.
- **Commercial tools.** Use them in batch mode only, and release licenses when you're done. See [Commercial tools](commercial-tools.md).
