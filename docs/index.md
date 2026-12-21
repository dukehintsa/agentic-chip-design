# Agentic Chip Design: Atoms to Systems

*From first-principles density functional theory to autonomous silicon design, with agents that run entirely on your own machine.*

A 14-week graduate course in two halves:

- **Part 1 (Weeks 1–7): physics to silicon, by hand.** Kohn–Sham DFT → nanosheet TCAD → compact models and SKY130 cell characterization → RTL and verification → synthesis and STA → OpenROAD place-and-route to GDSII → system-level DTCO.
- **Part 2 (Weeks 8–14): the same flows, driven by agents.** Tool-calling LLM agents with typed EDA tools, deterministic rewards, persistent design memory, multi-agent planning, governance gates, and honest benchmarking against non-LLM baselines.

<div class="grid cards" markdown>

- **[Syllabus](syllabus.md)**: weekly topics, outcomes, and [what changed from the original outline](syllabus-review.md)
- **[Lectures](lectures/index.md)**: detailed notes with equations, worked examples and review questions
- **[Slides](slides/index.md)**: reveal.js decks for every week (press `s` for speaker notes)
- **[Tutorials](tutorials/index.md)**: step-by-step labs, all tested end to end
- **[Setup](setup.md)**: one-command open-source toolchain plus the SKY130 PDK
- **[Offline local agents](offline-agents.md)**: local LLMs with no cloud, no API keys, and no data leaving the laptop

</div>

## What makes this course different

- **One running design and one running device.** A signed 8×8 MAC processing element (`mac8`) goes from RTL to GDS and is then tiled into a systolic array. A silicon nanosheet goes from DFT band structure to SPICE-level cell timing. Agents later redo these loops.
- **Everything runs offline.** All tools are open source: PySCF, DEVSIM, ngspice, Icarus, Yosys, OpenSTA, OpenROAD, Magic, Netgen and KLayout. Agents use a 4B-parameter open-weight model served by llama.cpp. Every agent lab was executed inside a network-less sandbox.
- **Agents are measured, not assumed.** Each agent is compared with random search or Bayesian optimization at an equal tool budget, using JSONL traces as evidence.
- **Optional commercial track.** Sentaurus, HSPICE, VCS/Xcelium, Genus and Innovus variants of the labs run on the department EDA servers. See [Commercial tools](commercial-tools.md).

## Quick start

```bash
git clone https://github.com/dukehintsa/agentic-chip-design.git && cd agentic-chip-design
bash setup/install.sh            # once, needs internet
source setup/acd_env.sh          # every shell
bash labs/week01/run_all.sh      # first lab
```
