#!/usr/bin/env bash
# Bootstrap SpriteOS Runtime inside a persistent Fly.io Sprite (:8080)
# Registers a persistent background process so it survives sleep-to-zero & restores.
# Usage (from host with flyctl authenticated):
#   flyctl sprites create spriteos-personal
#   flyctl sprites exec -s spriteos-personal -- bash /workspace/scripts/deploy_sprite.sh https://spriteos-control-plane.fly.dev
set -euo pipefail

CONTROL_PLANE_URL_ARG="${1:-${CONTROL_PLANE_URL:-https://spriteos-control-plane.fly.dev}}"
echo "=== Bootstrapping SpriteOS inside Fly.io Sprite ==="
export SPRITEOS_MODE=sprite
export CONTROL_PLANE_URL="$CONTROL_PLANE_URL_ARG"

# Verify zero provider secrets exist in Sprite environment
if env | grep -iE '^(BOX_TOKEN|PINECONE_API_KEY|DEEPGRAM_API_KEY|WORKOS_API_KEY|SPRITES_CONTROL_TOKEN|WORKOS_GUEST_SIGNING_SECRET)=' >/dev/null 2>&1; then
  echo "[ERROR] Forbidden secret detected inside Sprite env! Aborting."
  exit 1
fi
echo "[OK] Verified 0 provider or control secrets in Sprite environment."

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT/sprite-runtime"
uv sync --frozen || uv sync

# Write a clean non-secret launcher wrapper so Sprite HTTP service auto-starts on wake/restore
cat > /usr/local/bin/spriteos-serve <<EOF
#!/usr/bin/env bash
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
export SPRITEOS_MODE=sprite
export CONTROL_PLANE_URL="$CONTROL_PLANE_URL_ARG"
cd "$REPO_ROOT/sprite-runtime"
exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
EOF
chmod +x /usr/local/bin/spriteos-serve

echo "[OK] Launcher installed at /usr/local/bin/spriteos-serve (CONTROL_PLANE_URL=$CONTROL_PLANE_URL_ARG)"
echo "[NEXT] Register as Sprite HTTP service on port 8080, then snapshot Golden Checkpoint:"
echo "  sprite-env services create spriteos --cmd /usr/local/bin/spriteos-serve --http-port 8080"
echo "  flyctl sprites checkpoint create -s spriteos-personal --comment 'Golden clean SpriteOS baseline'"
