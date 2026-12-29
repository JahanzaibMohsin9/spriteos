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
(cd web && npm ci --no-audit --no-fund --prefer-offline && npm run build)
tar czf "$work/runtime.tgz" --exclude=__pycache__ -C sprite-runtime app pyproject.toml uv.lock
tar czf "$work/control.tgz" --exclude=__pycache__ \
  -C "$PWD/control-plane" app pyproject.toml uv.lock -C "$PWD/web/dist" --transform 's,^\./,static/,' .

# One command per Sprite does everything, because a Sprite falls asleep between slow calls. New code
# is unpacked beside the old and swapped in, so no old file is left behind.
install='set -e; cd "$1"; sprite-env keep-awake --for 180s >/dev/null || true
mkdir -p .new .old/$$; tar xzf /tmp/deploy.tgz -C .new
for f in $(ls .new); do if [ -e "$f" ]; then mv "$f" .old/$$/; fi; mv ".new/$f" "$f"; done
export PATH="$HOME/.local/bin:$PATH"; uv sync --frozen --no-dev
sprite-env services restart http >/dev/null
for n in $(seq 40); do curl -sf -m 2 localhost:8080/health >/dev/null && break; sleep 0.5; done
curl -sf -m 5 localhost:8080/health && echo " $(hostname) runs the new code"'
finish='
printf "#!/bin/bash\ncd $1 && exec .venv/bin/python -m app.owner\n" > set-owner-key
# Once a day this Sprite is woken, and it does the rest itself: see app/daily.py.
sprite-env automation get daily >/dev/null 2>&1 && how=update || how=create
sprite-env automation "$how" daily --cron "0 6 * * *" --wake --timeout 300 \
  --after sleep_if_woken >/dev/null && echo "It wakes once a day"'

send() {  # sprite, archive, folder, script. Safe to repeat, so a dropped connection is not the end.
  local n
  for n in $(seq 20); do
    flyctl sprites exec -o "$ORG" -s "$1" --no-stdin --no-port-forward \
      --file "$2:/tmp/deploy.tgz" -- bash -c "$4" install "$3" && return
    echo "Trying again ($n)"; sleep 5
  done
  echo "Gave up. Run this script again to finish."; return 1
}
# The personal Sprite goes first, so the control plane's check after an update meets the new code.
send "$PERSONAL" "$work/runtime.tgz" "$RUNTIME_DIR" "$install"
send "$CONTROL" "$work/control.tgz" "$CONTROL_DIR" "$install$finish"
echo "Deployed. Check it with: python scripts/judge_verify.py https://<the control Sprite's address>"
