#!/usr/bin/env bash
# One-time download (the ONLY step that needs internet) of the default local model:
# Qwen3-4B-Instruct-2507, 4-bit GGUF (~2.5 GB), Apache-2.0 licensed.
# After this, all agent labs run fully offline.
set -euo pipefail
DEST="${ACD_MODEL_GGUF:-$HOME/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf}"
URL="https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
mkdir -p "$(dirname "$DEST")"
if [ -s "$DEST" ]; then echo "already present: $DEST"; exit 0; fi
echo "downloading -> $DEST"
curl -L --fail --continue-at - -o "$DEST.part" "$URL"
mv "$DEST.part" "$DEST"
echo "done. sha256:"; sha256sum "$DEST"
