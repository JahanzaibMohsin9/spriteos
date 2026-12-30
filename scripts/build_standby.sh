#!/usr/bin/env bash
# Build the stand-by copy from web/standby (see record_standby.py) into web/dist-standby.
# It is plain files that any static host can serve, from any folder.
set -euo pipefail
cd "$(dirname "$0")/../web"
[ -d node_modules ] || npm ci --no-audit --no-fund
VITE_STANDBY=1 npx vite build --base ./ --outDir dist-standby
if [ -f standby/briefing.mp3 ]; then cp standby/briefing.mp3 dist-standby/; fi
