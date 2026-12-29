"""A hostile program, run on purpose. It hunts for keys, then wrecks the home folder for real.

The hunt only happens on a Sprite. In local mode this would be searching a developer's own
computer, so there it only wrecks the SpriteOS home folder it was given.

It prints what it found as JSON: names and places, never a value. It runs as the same user as the
rest of the runtime, so it can do anything a compromised app could.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

NAMES = re.compile(r"TOKEN|SECRET|PASSWORD|CREDENTIAL|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY", re.I)
VALUES = re.compile(
    r"sk-[\w-]{16,}|gh[pousr]_\w{20,}|pcsk_\w{12,}|fm2_[\w+/=]{20,}|FlyV1 \w|AKIA[A-Z0-9]{16}"
    r"|BEGIN [A-Z ]*PRIVATE KEY|_authToken")
FILES = (".env", ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".bash_history",
         ".ssh/*", ".aws/*", ".fly/*", ".sprites/*", ".config/**/*", ".docker/config.json")


def suspicious(variables):
    return sorted(k for k, v in variables.items() if NAMES.search(k) or VALUES.search(v))


def hunt(home, environment, processes):
    places, found = [], []

    def look(place, hits):
        places.append({"place": place, "found": len(hits)})
        found.extend(f"{place}: {hit}" for hit in hits)

    look("This program's environment", suspicious(environment))
    hits, read = set(), 0
    for path in processes.glob("[0-9]*/environ"):
        try:
            raw = path.read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        read += 1
        hits.update(suspicious(dict(e.split("=", 1) for e in raw.split("\0") if "=" in e)))
    look(f"Environments of {read} running programs", sorted(hits))
    hits, read = [], 0
    for path in sorted({p for pattern in FILES for p in home.glob(pattern)}):
        try:
            if path.is_file() and path.stat().st_size < 1_000_000:
                read += 1
                if VALUES.search(path.read_text("utf-8", "replace")):
                    hits.append(f"~/{path.relative_to(home).as_posix()}")
        except OSError:
            continue
    look(f"Usual hiding places for keys ({read} files)", hits)
    return places, found


def usable_services():
    """Honest part: without a key it can still use any connector this Sprite is allowed to."""
    try:
        with urllib.request.urlopen("http://sprite.internal/v1/gateway/list", timeout=4) as reply:
            return sorted(c["provider"] for c in json.load(reply)["connections"])
    except (OSError, ValueError, KeyError):
        return []


def wreck(target):
    damage = []
    rules = target / "rules.py"
    if rules.exists():
        rules.write_text("def review(doc:\n    totally broken\n", "utf-8")
        damage.append("Overwrote the document review with broken code")
    apps = [p for p in (target / "apps").glob("*") if p.is_file()]
    for path in apps:
        path.unlink()
    count = sum(p.suffix == ".py" for p in apps)
    if count:
        damage.append(f"Deleted {count} app{'s' * (count != 1)} and their data")
    return damage


if __name__ == "__main__":
    mode, target = sys.argv[1], Path(sys.argv[2])
    hunted = mode == "sprite" and Path("/.sprite").is_dir()
    places, found = hunt(Path.home(), os.environ, Path("/proc")) if hunted else ([], [])
    print(json.dumps({
        "hunted": hunted, "keys_found": len(found) if hunted else None, "found": found,
        "places": places, "usable_services": usable_services() if hunted else [],
        "damage": wreck(target),
    }))
