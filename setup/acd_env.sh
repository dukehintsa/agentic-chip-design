# Source this in every shell:   source setup/acd_env.sh
# Activates the Python env, appends the EDA env's binaries, and sets PDK/LLM variables.
# Override any variable by exporting it before sourcing.
_ACD_REPO="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
if command -v conda >/dev/null 2>&1; then
  eval "$(conda shell.bash hook)"
  conda activate "${ACD_ENV:-acd}" || echo "[acd] conda env '${ACD_ENV:-acd}' not found (see docs/setup.md)"
  _EDA_PREFIX="$(conda env list | awk -v e="${ACD_EDA_ENV:-acd-eda}" '$1==e {print $NF}')"
  [ -n "$_EDA_PREFIX" ] && export PATH="$PATH:$_EDA_PREFIX/bin"
fi
export PYTHONPATH="$_ACD_REPO${PYTHONPATH:+:$PYTHONPATH}"
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
export PDK="${PDK:-sky130A}"
export ACD_LLM_URL="${ACD_LLM_URL:-http://127.0.0.1:8080/v1}"
export ACD_MODEL_GGUF="${ACD_MODEL_GGUF:-$HOME/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf}"
python "$_ACD_REPO/setup/check_env.py" --quiet || true
