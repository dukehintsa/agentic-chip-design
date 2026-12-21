#!/usr/bin/env bash
# Start the local, OpenAI-compatible LLM server used by all agent labs (loopback only).
#   bash setup/start_llm.sh            # GPU if llama.cpp was built with CUDA/Metal, else CPU
#   ACD_CTX=16384 ACD_SLOTS=1 bash setup/start_llm.sh
# Alternative: Ollama ->  ollama pull qwen3:4b-instruct && export ACD_LLM_URL=http://127.0.0.1:11434/v1 ACD_LLM_MODEL=qwen3:4b-instruct
set -euo pipefail
MODEL="${ACD_MODEL_GGUF:-$HOME/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf}"
PORT="${ACD_PORT:-8080}"
SLOTS="${ACD_SLOTS:-2}"
CTX="${ACD_CTX:-$((16384 * SLOTS))}"
[ -s "$MODEL" ] || { echo "model not found: $MODEL (run setup/get_model.sh)"; exit 1; }
command -v llama-server >/dev/null || { echo "llama-server not on PATH (conda activate acd)"; exit 1; }
exec llama-server -m "$MODEL" --jinja \
  --host 127.0.0.1 --port "$PORT" \
  -c "$CTX" --parallel "$SLOTS" \
  -ngl "${ACD_GPU_LAYERS:-99}" -fa on -ctk q8_0 -ctv q8_0 \
  ${ACD_LLAMA_EXTRA:-}
