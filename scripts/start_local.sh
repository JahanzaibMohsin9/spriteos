#!/usr/bin/env bash
# Start SpriteOS on this computer, then open http://localhost:5173. Ctrl+C stops all three parts.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d web/node_modules ] || (cd web && npm ci --no-audit --no-fund)
trap 'kill $(jobs -p) 2>/dev/null' EXIT
(cd sprite-runtime && exec uv run uvicorn app.main:app --port 8080 --log-level warning) &
(cd control-plane && exec uv run uvicorn app.main:app --port 8090 --log-level warning) &
(cd web && exec npm run dev) &
wait
