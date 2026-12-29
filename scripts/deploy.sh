#!/usr/bin/env bash
# Put the current code on both Sprites. The services themselves must already be registered:
# they run `uvicorn app.main:app` on port 8080 from the two folders below.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # stops Git Bash on Windows from rewriting /home/... paths

ORG="${ORG:-personal}"
PERSONAL="${SPRITE_NAME:-spriteos-personal}"
CONTROL="${CONTROL_SPRITE:-spriteos-control}"
RUNTIME_DIR=/home/sprite/spriteos/sprite-runtime
CONTROL_DIR=/home/sprite/spriteos-cp

cd "$(dirname "$0")/.."
work=.deploy
mkdir -p "$work"
(cd web && npm ci --no-audit --no-fund && npm run build)
tar czf "$work/runtime.tgz" --exclude=__pycache__ -C sprite-runtime app pyproject.toml uv.lock
tar czf "$work/control.tgz" --exclude=__pycache__ \
  -C "$PWD/control-plane" app pyproject.toml uv.lock -C "$PWD/web/dist" --transform 's,^\./,static/,' .

# New code is unpacked beside the old and swapped in, so no old file is left behind.
install='set -e; cd "$1"; mkdir -p .new .old/$$; tar xzf /tmp/deploy.tgz -C .new
for f in $(ls .new); do if [ -e "$f" ]; then mv "$f" .old/$$/; fi; mv ".new/$f" "$f"; done
export PATH="$HOME/.local/bin:$PATH"; uv sync --frozen --no-dev'

retry() {  # every step here is safe to repeat, so a dropped connection is not the end
  local n
  for n in $(seq 20); do "$@" && return; echo "Trying again ($n)"; sleep 8; done
  echo "Gave up. Run this script again to finish."; return 1
}
restart() {  # a sleeping Sprite refuses a restart, so wake it first
  flyctl sprites exec -o "$ORG" -s "$1" --no-stdin --no-port-forward -- true &&
    flyctl sprites services restart http -o "$ORG" -s "$1"
}
send() {  # sprite, archive, folder
  retry flyctl sprites exec -o "$ORG" -s "$1" --no-stdin --no-port-forward \
    --file "$2:/tmp/deploy.tgz" -- bash -c "$install" install "$3"
}
# The personal Sprite goes first, so the control plane's check after an update meets the new code.
send "$PERSONAL" "$work/runtime.tgz" "$RUNTIME_DIR"
retry restart "$PERSONAL"
send "$CONTROL" "$work/control.tgz" "$CONTROL_DIR"
retry flyctl sprites exec -o "$ORG" -s "$CONTROL" --no-stdin --no-port-forward -- bash -c \
  "printf '#!/bin/bash\ncd $CONTROL_DIR && exec .venv/bin/python -m app.owner\n' > $CONTROL_DIR/set-owner-key"
retry restart "$CONTROL"
# Once a day the control Sprite is woken, and it does the rest itself: see app/daily.py.
retry flyctl sprites exec -o "$ORG" -s "$CONTROL" --no-stdin --no-port-forward -- bash -c \
  'set -- daily --cron "0 6 * * *" --wake --timeout 300 --after sleep_if_woken
   sprite-env automation get daily >/dev/null 2>&1 && how=update || how=create
   sprite-env automation "$how" "$@"'
echo "Deployed. Check it with: python scripts/judge_verify.py https://<the control Sprite's address>"
