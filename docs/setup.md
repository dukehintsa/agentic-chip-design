# Toolchain install

The whole course runs on a laptop with open-source tools, and runs **offline** after a one-time install.

| Requirement | Minimum | Recommended |
|---|---|---|
| OS | Linux x86_64, or Windows 11 + WSL2 (Ubuntu 22.04+) | same |
| RAM | 8 GB | 16 GB |
| Disk | 12 GB | 20 GB |
| GPU | none (CPU inference works, ~3–10× slower) | NVIDIA ≥ 6 GB VRAM or Apple Silicon |

!!! note "macOS"
    The EDA binaries in `environment-eda.yml` are linux-64 builds. On macOS, run the EDA labs (W3–W6) in the IIC-OSIC-TOOLS Docker image (`hpretl/iic-osic-tools`), which ships the same tools and SKY130. Run the Python and agent labs (W1, W2, W8–W14) natively: llama.cpp uses Metal automatically.

## 1. One-command install

```bash
git clone https://github.com/dukehintsa/agentic-chip-design.git
cd agentic-chip-design
bash setup/install.sh          # ~15-30 min, needs internet once
```

`install.sh` does four things:

1. **`acd-eda` env.** Creates it from `environment-eda.yml`: Yosys 0.38, OpenROAD (with OpenSTA as `sta`), Icarus Verilog, ngspice 41, Magic, Netgen and KLayout, all from the LiteX-Hub channel. These builds pin Python 3.8, so they live in a separate environment.
2. **`acd` env.** Creates it from `environment.yml`: Python 3.11, NumPy/SciPy, PySCF, DEVSIM, scikit-learn, llama.cpp (CUDA or CPU build), MkDocs, and the course library `acd` installed in editable mode.
3. **SKY130 PDK.** Installs it with `ciel` into `~/.ciel`. The labs were tested with open_pdks `792ef670…`.
4. **Local model.** Downloads the default model, Qwen3-4B-Instruct-2507 Q4_K_M GGUF (2.5 GB, Apache-2.0).

In every new terminal:

```bash
source setup/acd_env.sh        # activates acd, appends acd-eda/bin to PATH, sets PDK_ROOT, ACD_LLM_URL
python setup/check_env.py      # prints a table of what's available
```

Expected output on a complete install:

```text
yosys             ok           W5,W6,W11,W12
sta               ok           W5,W12
openroad          ok           W6,W12
iverilog          ok           W4,W11
vvp               ok           W4,W11
ngspice           ok           W3,W10
magic             ok           W6
netgen            ok           W6
klayout           ok           W6 (optional)
llama-server      ok           W8-W14 (or Ollama)
numpy             ok           all
...
SKY130 PDK        ok           W3,W5,W6
local LLM server  up           W8-W14
```

## 2. Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PDK_ROOT` | `~/.ciel` | directory containing `sky130A/` |
| `PDK` | `sky130A` | PDK variant |
| `ACD_LLM_URL` | `http://127.0.0.1:8080/v1` | OpenAI-compatible local endpoint |
| `ACD_LLM_MODEL` | `local` | model name (needed for Ollama, ignored by llama-server) |
| `ACD_MODEL_GGUF` | `~/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | model file for `start_llm.sh` |
| `ACD_RUNS` | `<repo>/runs` | where every lab writes outputs |
| `ACD_ALLOW_REMOTE` | unset | set to `1` to allow a non-loopback LLM endpoint (e.g. a department GPU box) |

## 3. Running a lab

Every lab has the same shape:

```bash
bash labs/week05/run_all.sh        # runs the whole lab, writes runs/week05/...
pytest tests/test_week05.py -q     # fast smoke tests
```

The tutorial pages walk through the same steps one at a time and show the expected output.

## 4. Manual / alternative installs

??? note "PDK without ciel"
    Any `open_pdks` build of `sky130A` works. Point `PDK_ROOT` at the directory that *contains* `sky130A/`. The labs need these:

    - `libs.ref/sky130_fd_sc_hd/{lib,lef,techlef,gds,spice,verilog}`
    - `libs.tech/{ngspice,magic,netgen}`

??? note "Docker (any OS)"
    Start a shell in the IIC-OSIC-TOOLS image (`hpretl/iic-osic-tools`). Its README describes the shell and VNC launch scripts. Mount this repository, then run:
    ```bash
    pip install pyscf devsim scikit-learn && export PDK_ROOT=/foss/pdks PYTHONPATH=$PWD
    ```
    Tool versions in the image differ from the tested ones. OpenROAD Tcl syntax in particular changes between releases.

??? note "GPU acceleration for llama.cpp"
    conda-forge's `llama.cpp` package has CUDA builds, and the solver usually picks one automatically on machines with an NVIDIA driver. Check with `llama-server --list-devices`. If it shows no CUDA device, or the CUDA build doesn't match your GPU architecture (`device kernel image is invalid`), build from source:
    ```bash
    git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
    cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=native && cmake --build build -j
    export PATH=$PWD/build/bin:$PATH
    ```
    Alternatively, install [Ollama](https://ollama.com), which ships GPU support and an OpenAI-compatible `/v1` endpoint. See [Offline local agents](offline-agents.md).

## 5. Building this website locally

```bash
python tools/build_slides.py      # slides/*.md -> docs/slides/*.html (reveal.js)
mkdocs serve                      # http://127.0.0.1:8000
```
