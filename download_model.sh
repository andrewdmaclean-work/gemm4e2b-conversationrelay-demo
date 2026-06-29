#!/bin/bash
# ──────────────────────────────────────────────────────────────────────────────
# One-shot setup for the Gemma backend.
#
# This script:
#   1. Installs Ollama if it isn't already installed.
#   2. Starts the Ollama server in the background if it isn't already running.
#   3. Pulls the Gemma 4 model so it's cached locally.
#
# Ollama is a local model runner. It downloads and serves the LLM as a small
# HTTP service on localhost:11434. server.py talks to that service — it never
# loads the model itself, which is why the same code works on a Mac or a cloud
# GPU. You only need to run this script once per machine / per model.
#
# Usage:
#   ./download_model.sh          # gemma4:e2b-it-qat (GGUF, works on Mac + cloud)
#   ./download_model.sh mlx      # gemma4:e2b-mlx (MLX, Mac-only, faster)
#   ./download_model.sh <tag>    # any Ollama model tag
# ──────────────────────────────────────────────────────────────────────────────

# NOTE: no `set -e` — we handle failures explicitly so we can fall back.

OLLAMA_HOST_URL="${OLLAMA_URL:-http://localhost:11434}"

# Primary + fallback model tags. If the requested model can't be pulled, we
# fall back to progressively safer choices so the demo still works.
case "${1:-}" in
  ""|qat)  MODEL="gemma4:e2b-it-qat"; FALLBACKS=("gemma4:e2b" "gemma3:1b") ;;
  mlx)     MODEL="gemma4:e2b-mlx";    FALLBACKS=("gemma4:e2b-it-qat" "gemma3:1b") ;;
  *)       MODEL="$1";                FALLBACKS=() ;;
esac

die() { echo "Error: $*" >&2; exit 1; }

# --- 1. Install Ollama if missing ---------------------------------------------
if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama not found — installing..."
  if [ "$(uname)" = "Darwin" ]; then
    if command -v brew >/dev/null 2>&1; then
      brew install --cask ollama || echo "Homebrew install failed, trying direct install..."
    fi
  fi
  # Fallback / Linux: official install script
  if ! command -v ollama >/dev/null 2>&1; then
    if command -v curl >/dev/null 2>&1; then
      curl -fsSL https://ollama.com/install.sh | sh
    fi
  fi
  command -v ollama >/dev/null 2>&1 \
    || die "Could not install Ollama automatically. Install it from https://ollama.com/download and re-run."
  echo "Ollama installed."
else
  echo "Ollama already installed."
fi

# --- 2. Make sure the Ollama server is running --------------------------------
is_up() { curl -sf "$OLLAMA_HOST_URL/api/version" >/dev/null 2>&1; }

if ! is_up; then
  echo "Starting Ollama server in the background..."
  ollama serve >/tmp/ollama.log 2>&1 &
  for _ in $(seq 1 20); do
    is_up && break
    sleep 1
  done
  is_up || die "Ollama server didn't start. Check /tmp/ollama.log"
  echo "Ollama server is up."
else
  echo "Ollama server already running."
fi

# --- 3. Pull the model, with retries and fallbacks ----------------------------
already_have() { ollama list 2>/dev/null | awk '{print $1}' | grep -qx "$1"; }

pull_with_retry() {
  local tag="$1" attempt
  if already_have "$tag"; then
    echo "Model '$tag' already present — skipping download."
    return 0
  fi
  for attempt in 1 2 3; do
    echo "Pulling $tag (attempt $attempt/3)..."
    if ollama pull "$tag"; then
      return 0
    fi
    echo "Pull failed (attempt $attempt). Retrying in 3s..."
    sleep 3
  done
  return 1
}

PULLED=""
for tag in "$MODEL" "${FALLBACKS[@]}"; do
  if pull_with_retry "$tag"; then
    PULLED="$tag"
    [ "$tag" != "$MODEL" ] && echo "⚠️  Fell back to '$tag' (couldn't get '$MODEL')."
    break
  fi
  echo "Could not pull '$tag'."
done

[ -n "$PULLED" ] || die "Failed to pull any model. Check your network / Ollama logs (/tmp/ollama.log)."

echo ""
echo "✅ Setup complete. Model '$PULLED' is ready."
echo ""
echo "Start the voice server with:"
if [ "$PULLED" = "gemma4:e2b-it-qat" ]; then
  echo "  uvicorn server:app --host 0.0.0.0 --port 8080"
else
  echo "  OLLAMA_MODEL=$PULLED uvicorn server:app --host 0.0.0.0 --port 8080"
fi
