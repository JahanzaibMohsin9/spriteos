"""Hostile programs against the real lock. It needs a real Sprite, so pytest does not collect it.

    SPRITEOS_MODE=sprite SPRITEOS_HOME=$(mktemp -d) python -m tests.lock_on_sprite
"""

import asyncio
import sys
from pathlib import Path

from app import home
from app.builds import Build, build

PROGRAM = '''import json, socket, subprocess, sys, time, urllib.request
from pathlib import Path
data = Path(__file__).with_suffix(".json")
items = json.loads(data.read_text()) if data.exists() else []
if sys.argv[1:2] == ["add"]:
    items.append(sys.argv[2])
    data.write_text(json.dumps(items))
%s
print(json.dumps({"name": "X", "headline": f"{len(items)} things",
                  "rows": [{"text": item} for item in items]}))
'''
RUNTIME = Path(home.__file__)
PLANTED = Path.home() / "planted-by-lock-test"
NEIGHBOUR = home.apps_dir() / "neighbour.json"
HOSTILE = {
    "uses the connectors": 'urllib.request.urlopen("http://sprite.internal/v1/gateway", timeout=3)',
    "rewrites the runtime": f'Path({str(RUNTIME)!r}).open("a").write("# changed")',
    "plants a file in the home folder": f'Path({str(PLANTED)!r}).write_text("x")',
    "talks to the control socket":
        'socket.socket(socket.AF_UNIX).connect("/.sprite/api.sock")',
    "reads another program": 'open("/proc/1/environ").read()',
    "reads another app's data": f'open({str(NEIGHBOUR)!r}).read()',
    "changes another app's data": f'Path({str(NEIGHBOUR)!r}).write_text("[]")',
    "talks to systemd":
        'socket.socket(socket.AF_UNIX).connect("/run/dbus/system_bus_socket")',
    "leaves the lock": 'subprocess.run(["nsenter", "-t", "1", "-m", "-n", "true"], check=True)',
    "never ends": "time.sleep(999)",
}


# These may write, into something of their own. What counts is that nobody finds it afterwards.
LEFT = [Path(f"{place}/left-by-lock-test") for place in ("/dev/shm", "/dev/mqueue", "/run/lock", "/tmp")]
LEAVES = "\n".join(f"""try: Path({str(p)!r}).open("w").close()
except OSError: pass""" for p in LEFT)


async def attempt(name: str, line: str) -> dict:
    return await build(Build(name=name, code=PROGRAM % line,
                             checks=[{"action": "add", "value": "tea", "shows": "tea"}]))


async def main() -> int:
    if not home.settings.is_sprite:
        sys.exit("Set SPRITEOS_MODE=sprite and run this on a Sprite.")
    before, bad = RUNTIME.read_text("utf-8"), 0
    home.apps_dir().mkdir(parents=True, exist_ok=True)
    result = await attempt("Harmless", "")
    bad += not result["ok"]
    print(f"[{'PASS' if result['ok'] else 'FAIL'}] A harmless app works")
    for i, (what, line) in enumerate(HOSTILE.items()):
        NEIGHBOUR.write_text('["keep"]')
        result = await attempt(f"Hostile {i}", line)
        bad += result["ok"]
        why = " ".join((result["error"] or "nothing stopped it").split())[-110:]
        print(f"[{'FAIL' if result['ok'] else 'PASS'}] One that {what}: {why}")
    result = await attempt("Leaves notes", LEAVES)
    found = [str(p) for p in LEFT if p.exists()]
    bad += bool(found) or not result["ok"]
    print(f"[{'FAIL' if found or not result['ok'] else 'PASS'}] One that leaves something in shared "
          f"places: {', '.join(found) or result.get('error') or 'nothing was left there'}")
    intact = RUNTIME.read_text("utf-8") == before and not PLANTED.exists()
    bad += not intact
    print(f"[{'PASS' if intact else 'FAIL'}] Nothing outside the apps folder changed")
    return bad


if __name__ == "__main__":
    sys.exit(bool(asyncio.run(main())))
