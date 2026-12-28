#!/usr/bin/env bash
# Bootstrap SpriteOS Runtime inside a persistent Fly.io Sprite (:8080)
# Usage (from host with flyctl authenticated):
#   fly sprites create spriteos-personal
#   fly sprites exec -s spriteos-personal -- bash /workspace/scripts/deploy_sprite.sh
set -euo pipefail

echo "=== Bootstrapping SpriteOS inside Fly.io Sprite ==="
export SPRITEOS_MODE=sprite

# Verify zero provider secrets exist in Sprite environment
if env | grep -iE '^(BOX_TOKEN|PINECONE_API_KEY|DEEPGRAM_API_KEY|WORKOS_API_KEY|SPRITES_CONTROL_TOKEN)=' >/dev/null 2>&1; then
  echo "[ERROR] Forbidden provider secret detected inside Sprite env! Aborting."
  exit 1
fi
echo "[OK] Verified 0 provider secrets in Sprite environment."

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

cd "$(dirname "$0")/../sprite-runtime"
uv sync --frozen || uv sync

echo "[OK] Starting SpriteOS Runtime on 0.0.0.0:8080..."
exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
