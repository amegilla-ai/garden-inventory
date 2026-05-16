#!/usr/bin/env bash
# Launch llama-server with Gemma 4 26B-A4B for garden-inventory.
# Port 8060, OpenAI-compatible endpoint at /v1.
#
# Usage: scripts/launch-llm.sh [gguf_path] [port] [ctx] [np]

set -euo pipefail

LLAMA_BIN="${LLAMA_BIN:-$HOME/llama.cpp/build/bin/llama-server}"
SLOT_DIR="${SLOT_DIR:-/tmp/llama-garden-slots}"

# Default GGUF: Gemma 4 26B-A4B from the HuggingFace hub cache. Override by
# passing a path as the first argument, or set HF_HUB so it resolves elsewhere.
HF_HUB="${HF_HUB:-$HOME/.cache/huggingface/hub}"
GGUF="${1:-$HF_HUB/models--unsloth--gemma-4-26b-a4b-it-gguf/snapshots/2f6caf1733f31c87fdcfda391e978120033609a0/gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf}"
PORT="${2:-8060}"
# Multimodal projector - lets the same server answer vision requests (the app's
# VLM positional-labelling stage). Sits next to the GGUF in the snapshot dir.
MMPROJ="${MMPROJ:-$(dirname "$GGUF")/mmproj-BF16.gguf}"
CTX="${3:-32768}"
NP="${4:-2}"

mkdir -p "$SLOT_DIR"

if [[ ! -x "$LLAMA_BIN" ]]; then
  echo "llama-server not found at $LLAMA_BIN" >&2
  exit 1
fi

if [[ ! -f "$GGUF" ]]; then
  echo "GGUF file not found: $GGUF" >&2
  exit 1
fi

echo "Starting Gemma llama-server for garden-inventory"
echo "  model: $GGUF"
echo "  port:  $PORT"
echo "  ctx:   $CTX  ($((CTX / NP)) tokens per slot)"
echo "  slots: $NP"
echo

MMPROJ_ARGS=()
if [[ -f "$MMPROJ" ]]; then
  MMPROJ_ARGS=(--mmproj "$MMPROJ")
  echo "  mmproj: $MMPROJ"
else
  echo "  mmproj: not found at $MMPROJ - server will be text-only" >&2
fi

exec "$LLAMA_BIN" \
  -m "$GGUF" \
  "${MMPROJ_ARGS[@]}" \
  --host 127.0.0.1 --port "$PORT" \
  -c "$CTX" -np "$NP" \
  -ngl 99 \
  --jinja \
  --slot-save-path "$SLOT_DIR" \
  --metrics \
  -fa on
