# Agentic Chip Design: Atoms to Systems

A 14-week graduate course that runs from first-principles DFT to autonomous, agentic silicon design, with all agents running **offline on local open-weight models**.

**Course website:** https://dukehintsa.github.io/agentic-chip-design/

| | |
|---|---|
| Part 1 (W1–7) | DFT (PySCF) → device physics and TCAD (DEVSIM) → compact models and SKY130 cell characterization (ngspice) → RTL and verification (Icarus, Yosys formal) → synthesis and STA (Yosys, OpenSTA) → place-and-route to GDSII (OpenROAD, Magic, Netgen) → system DTCO |
| Part 2 (W8–14) | Tool-calling LLM agents over the same flows: ReAct, typed EDA tools, BO and surrogates, multi-agent sizing, spec→RTL self-debug, PPA closure, hierarchical DTCO, governance (L1–L5), benchmarking and red-teaming |

## Repository layout

```
acd/            shared Python library: local LLM client, tool registry, agent loop, memory, governance, EDA runner
labs/weekNN/    runnable lab code (each has run_all.sh)
labs/common/    shared RTL (mac8 running design)
labs/commercial commercial-tool variants (Sentaurus, HSPICE, VCS/Xcelium, Genus, ...)
docs/           website sources (MkDocs Material): lecture notes, tutorials, syllabus
slides/         reveal.js slide sources (markdown) -> docs/slides/*.html via tools/build_slides.py
setup/          install, environment, local-LLM and offline-sandbox scripts
tests/          pytest smoke tests
```

## Quick start

```bash
bash setup/install.sh          # once (conda envs, SKY130 via ciel, 2.5 GB local model)
source setup/acd_env.sh        # every shell
python setup/check_env.py
bash labs/week01/run_all.sh
bash setup/start_llm.sh &      # for agent labs (weeks 8-14)
bash setup/offline_run.sh python labs/week08/run_agent.py   # prove it runs with no network
```

## Building the site

```bash
python tools/build_slides.py && mkdocs serve
```

## License

Course text and slides: CC BY 4.0. Code: MIT. SKY130 PDK: Apache-2.0 (not redistributed here).
