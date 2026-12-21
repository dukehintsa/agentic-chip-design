# What changed and why (syllabus review)

This page reviews the original 3-page outline, *Agentic Chip Design: Atoms to Systems*, and explains each change in the [revised syllabus](syllabus.md). The original arc stays: seven weeks of physics-to-silicon ground truth followed by seven weeks of agentic orchestration. Most changes make the course **teachable in 14 weeks, reproducible on a laptop, and honest about what agents add**.

## Strengths kept as-is

- **Two-halves structure.** Students build each tool flow by hand before they let an agent drive it. They can't judge or debug an agent that runs a flow they don't understand.
- **Vertical stack.** One course runs from Kohn–Sham to GDSII and system energy. Few courses cover this range, and it's what makes cross-layer DTCO agents meaningful.
- **Deterministic reward signals** (exit codes, slack, DRC counts). This is the right foundation for agentic EDA. Chip design has unusually good automatic verifiers compared with most LLM application areas.
- **Five architectural layers** (orchestration, planning, memory, governed autonomy, model interoperability). They work well as an organizing scheme for Part 2.

## Issues found and fixes

### 1. No running design or data thread

**Issue.** Each week introduced a new artifact, so the "atoms to systems" story stayed a slogan.
**Fix.** Two threads now run through the whole course:

- **Device thread:** Si/HfO₂ DFT (W1) → nanosheet electrostatics + DEVSIM TCAD (W2) → compact-model fit + SKY130 cell characterization (W3) → agentic redo in W9/W10.
- **Design thread:** a signed 8×8 MAC processing element, `mac8`. It's verified (W4), synthesized/STA'd (W5), placed and routed to GDS (W6), tiled into a systolic-array DTCO model (W7), regenerated from spec by an agent (W11), and PPA-tuned by an agent (W12).

### 2. Toolchain, PDK and compute were unspecified

**Issue.** The syllabus named commercial-class capabilities (TCAD, BSIM-CMG, MCMM signoff, P&R) but no tools, PDK, or hardware requirements. This was the biggest risk to running the course.
**Fix.** The primary track is **fully open source and runs offline on a laptop**: PySCF, DEVSIM, ngspice, Icarus Verilog, Yosys, OpenSTA, OpenROAD, Magic, Netgen and KLayout, with the **SkyWater SKY130** open PDK. An optional [commercial track](commercial-tools.md) maps each lab to Sentaurus, HSPICE/Spectre, VCS/Xcelium, DC/Genus, Innovus and Calibre on the department servers. Every lab ships a `run_all.sh` that was executed end to end before publication.

### 3. Part 2 assumed cloud LLMs without addressing IP and cost

**Issue.** Agentic EDA sends netlists, PDK data and design intent to a model. Under foundry NDAs this is often **not allowed** to leave the building. The original syllabus deferred "on-premise model deployment and IP protection" to Week 14.
**Fix.** **Local, offline models are the default from Week 8.** The course library `acd` talks only to a loopback OpenAI-compatible endpoint (llama.cpp or Ollama) and refuses remote endpoints unless that is explicitly allowed. All agent labs were tested with a 4-billion-parameter model (Qwen3-4B-Instruct, 4-bit, about 2.5 GB) inside a Linux network namespace with **no internet access**. See [Offline local agents](offline-agents.md).

### 4. Evaluation and safety came too late

**Issue.** pass@k, security and benchmarking appeared only in Week 14, after students had built six weeks of agents without measuring them.
**Fix.** Every agent lab from Week 8 on:

- compares against a **non-LLM baseline** (random search, Bayesian optimization, or a scripted flow)
- logs JSONL traces
- reports tool calls, tokens and wall time

Tool-output prompt injection is introduced in Week 8 ("tool results are data, not instructions") and red-teamed in Week 14.

### 5. Several weeks were overloaded

| Week | Original scope | Change |
|---|---|---|
| 1 | DFT theory + Si + high-κ + 2D + defects + dielectric constant | Lab focuses on Si (bands, gap, m\*). HfO₂/MoS₂ and defect formation energies are covered in lecture and offered as extensions. The PBE band-gap error is taught explicitly. |
| 2 | FinFET + GAA + CFET + RDF + LER + self-heating + traps | Lab centers on a GAA nanosheet. CFET and self-heating are lecture-only. RDF/LER are handled as a Pelgrom-style Monte Carlo on V<sub>t</sub>. |
| 3 | BSIM-CMG fitting + SPICE + SRAM + Liberty + LEF across PVT | BSIM-CMG is taught conceptually. Students fit a **virtual-source** model, which can actually be fitted in one lab. Liberty characterization covers one cell at two corners. |
| 6 | Macro placement + PDN + IR + CTS + routing + DRC + LVS + PEX | One scripted OpenROAD flow covers every stage on a small block. IR drop and PEX are reported but not signed off. |
| 13 | Multi-agent + memory + governance + **RLHF** + L1–L5 | "RLHF checkpoints" became **human approval gates and preference logging**. RLHF is a model-training procedure that can't be done meaningfully in a week. Autonomy levels L1–L5 are now **defined** (adapted from SAE J3016) and enforced in code. |

### 6. Acronym collision: DFT

In chip design, "DFT" usually means *design-for-test* (scan, ATPG, BIST). Here it means *density functional theory*. The revised syllabus says so in Week 1, and design-for-test is written **DfT** wherever it appears.

### 7. Missing learning outcomes, prerequisites and assessment

The original outline had no prerequisites, no measurable learning outcomes, no grading, and no rubric for the two milestones. The revised syllabus adds all of these ([Assessment](assessment.md), [Midterm](midterm.md), [Capstone](capstone.md)). It also adds a **capstone proposal checkpoint in Week 10**, so final projects don't start in Week 13.

### 8. Missing topics now mentioned

- **Reliability** (BTI, HCI, TDDB, electromigration) is briefly covered in W2 and W6. It's where DFT/atomistic tools such as Ginestra feed signoff.
- **Design-for-test (DfT)** gets one lecture segment in W5 (scan insertion), because agents that edit RTL must not break testability.
- **Agent failure modes** are covered: hallucinated tool arguments, reward hacking (e.g., an agent "fixing" timing by deleting a constraint), and context-window overflow from long EDA logs.

### 9. "License cost per PPA gain"

With an open-source primary track, license cost is zero. That metric became **compute cost per PPA gain**: GPU-seconds, tool-seconds and LLM tokens. License-aware scheduling is discussed in the commercial track.

## Things deliberately *not* changed

- The 7 + 7 split. A 5 + 9 split was considered. It was rejected because the agents in Part 2 are only as good as the student's grasp of the flows in Part 1.
- The ambition of the capstone (two or more abstraction layers, verified PPA report). The labs are designed so that W8–W13 artifacts compose directly into it.
