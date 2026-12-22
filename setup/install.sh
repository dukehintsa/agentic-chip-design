#!/usr/bin/env bash
# One-time course install (Linux x86_64 or WSL2). Needs internet ONCE; everything after is offline.
#   bash setup/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
command -v conda >/dev/null || { echo "Install Miniforge first: https://github.com/conda-forge/miniforge"; exit 1; }
echo "== 1/4  EDA env (yosys, openroad, sta, iverilog, ngspice, magic, netgen, klayout)"
conda env list | grep -q '^acd-eda ' || conda env create --solver=libmamba -f environment-eda.yml
echo "== 2/4  Python env (numpy/scipy, pyscf, devsim, scikit-learn, llama.cpp, mkdocs)"
conda env list | grep -q '^acd ' || conda env create --solver=libmamba -f environment.yml
eval "$(conda shell.bash hook)"; conda activate acd
echo "== 3/4  SKY130 PDK via ciel"
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
ciel enable --pdk-family sky130 "${SKY130_VERSION:-792ef67037d74c8c51811eab3ce23cf793491296}" || \
  echo "!! ciel failed - see docs/setup.md for a manual PDK install"
echo "== 4/4  Local model (~2.5 GB)"
bash setup/get_model.sh
echo; echo "Done. In every new shell:  source setup/acd_env.sh"
python setup/check_env.py || true
