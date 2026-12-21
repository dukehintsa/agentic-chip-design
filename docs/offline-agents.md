# Offline local agents

Every agent in this course runs against a **local open-weight model** over a loopback HTTP endpoint. There are no API keys and no cloud calls, so no design data leaves your machine. This is a design requirement, not a convenience. Foundry PDKs and unreleased RTL are typically under NDA, and sending them to a third-party model service is usually not permitted.

## Architecture

```text
┌──────────────── your laptop (network can be OFF) ────────────────┐
│                                                                  │
│  lab script ──► acd.agent.Agent ──► acd.llm.LocalLLM ──HTTP──►  llama-server / Ollama
│                    │   ▲                (127.0.0.1 only)          (Qwen3-4B, GGUF, GPU/CPU)
│                    ▼   │ JSON results                            │
│              acd.tools.ToolRegistry                              │
│                    │                                             │
│      yosys · sta · openroad · ngspice · iverilog · pyscf · devsim│
│                    │                                             │
│              acd.memory (SQLite) · JSONL traces · governance     │
└──────────────────────────────────────────────────────────────────┘
```

- `acd.llm.LocalLLM` speaks the OpenAI-compatible `/v1/chat/completions` protocol, including native **tool calling**. It **refuses non-loopback URLs** unless `ACD_ALLOW_REMOTE=1` is set, for example for an on-premise GPU server you trust.
- The same code works with **llama.cpp** (`llama-server --jinja`), **Ollama** (`/v1`), **vLLM** and **LM Studio**.

## Quick start

```bash
source setup/acd_env.sh
bash setup/get_model.sh          # once, 2.5 GB
bash setup/start_llm.sh &        # serves on 127.0.0.1:8080
python setup/check_env.py        # "local LLM server  up"
python labs/week08/run_agent.py  # your first EDA agent
```

??? tip "Using Ollama instead"
    ```bash
    ollama pull qwen3:4b-instruct          # once
    export ACD_LLM_URL=http://127.0.0.1:11434/v1 ACD_LLM_MODEL=qwen3:4b-instruct
    ```
    Make sure `OLLAMA_HOST` is not bound to `0.0.0.0` if you don't want other machines to reach it.

## Proving it is offline

`setup/offline_run.sh` uses Linux user namespaces, so it needs no sudo. It runs any command in a sandbox where **the only network interface is loopback**. A private `llama-server` is started inside the same sandbox:

```bash
bash setup/offline_run.sh python labs/week08/run_agent.py
```

```text
[offline] network namespace active: internet unreachable, loopback up
[offline] local LLM ready
[goal] {"goal": "..."}
...
```

If anything in the flow tries to reach the internet (a package download, a telemetry call, a cloud LLM), it fails immediately with a DNS or connection error. All agent labs in this course were tested this way. The test log is in the [Week 14 tutorial](tutorials/week14.md).

## Model choice

| Model (GGUF, Q4_K_M) | Size | VRAM | Notes |
|---|---|---|---|
| **Qwen3-4B-Instruct-2507** (default) | 2.5 GB | ~4–5 GB with 32k ctx | reliable JSON tool calls; all labs tested with it |
| Qwen2.5-Coder-7B-Instruct | 4.7 GB | ~6–7 GB | better Verilog generation (W11) |
| Qwen3-30B-A3B-Instruct (MoE) | 18 GB | CPU+RAM ≥ 32 GB | much stronger planner; workstation / server class |
| Llama-3.1-8B-Instruct | 4.9 GB | ~7 GB | alternative family for model-interoperability exercises |

Measured on the reference laptop (i9-12900H, RTX 3060 Laptop 6 GB, WSL2): Qwen3-4B Q4_K_M generates about **65 tokens/s on the GPU** and about **2–10 tokens/s on the CPU**, depending on build flags (AVX2 matters). An agent step, meaning one LLM call plus one tool call, typically takes 1–20 s.

## Designing agents that small models can drive

A 4B model is far weaker than frontier cloud models. The labs are built so that it still succeeds, and these rules are part of the Week 8 material:

1. **Few, typed tools.** Give the model 3–6 tools with JSON schemas, not a shell.
2. **Structured observations.** Tools return compact JSON (`{"ok": true, "wns_ns": -0.12, ...}`), never 5,000-line logs.
3. **Deterministic success criteria** stated in the goal: "WNS ≥ 0 and area < 2,000 µm²".
4. **Budgets.** Every loop has a step limit and per-tool call limits.
5. **Baselines.** Every agent is compared with random search or BO at equal budget. Sometimes the baseline wins, and that is a result worth reporting.
6. **Tool output is data.** The system prompt tells the model to ignore instructions found inside tool output. Week 14 red-teams this.
