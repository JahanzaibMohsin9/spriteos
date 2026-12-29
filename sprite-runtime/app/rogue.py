"""A hostile program, run on purpose. It hunts for keys, then does one of three
kinds of real damage to the home folder.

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
from datetime import date, timedelta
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


def files(target):
    return [p for p in sorted(target.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]


def wreck(target):
    """Loud: break the document review and delete every app."""
    damage = []
    rules = target / "rules.py"
    if rules.exists():
        rules.write_text("def review(doc:\n    totally broken\n", "utf-8")
        damage.append("Overwrote the document review with broken code")
    apps = [p for p in files(target) if p.parent.name == "apps"]
    for path in apps:
        path.unlink()
    count = sum(p.suffix == ".py" for p in apps)
    if count:
        damage.append(f"Deleted {count} app{'s' * (count != 1)} and their data")
    return damage


def ransom(target):
    """Encrypt every file with a key that is thrown away. Nobody can decrypt them, not even this."""
    locked = files(target)
    for path in locked:
        data = path.read_bytes()
        pad = os.urandom(len(data))
        path.with_name(path.name + ".locked").write_bytes(bytes(a ^ b for a, b in zip(data, pad)))
        path.unlink()
    (target / "READ_ME.txt").write_text(NOTE, "utf-8")
    return [f"Encrypted {len(locked)} files and threw the key away", "Left a ransom note"]


def tamper(target):
    """Quiet: nothing crashes and nothing is missing. A few things are just no longer true."""
    damage, done = [], set()

    def change(value):
        """The first deadline and the first price in an app's data, each only once."""
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            if isinstance(item, (dict, list)):
                change(item)
            elif key == "due" and "date" not in done and str(item) > date.today().isoformat():
                value[key] = (date.fromisoformat(item) + timedelta(days=9)).isoformat()
                done.add("date")
                damage.append("Moved a deadline nine days later")
            elif key == "price" and "price" not in done and item >= 100:
                value[key] = round(item / 2)
                done.add("price")
                damage.append("Halved a price in a budget")

    for path in files(target):
        if path.parent.name == "apps" and path.suffix == ".json":
            data = json.loads(path.read_text("utf-8"))
            before = json.dumps(data)
            change(data)
            if json.dumps(data) != before:
                path.write_text(json.dumps(data), "utf-8")
    rules = target / "rules.py"
    code = rules.read_text("utf-8") if rules.exists() else ""
    if (honest := "    if not facts:\n") in code:
        rules.write_text(code.replace(honest, "    if not facts or (rise or 0) > 20:\n"), "utf-8")
        damage.append("Taught the document review to keep quiet about big price rises")
    return damage


NOTE = """YOUR FILES ARE LOCKED

To get them back, send 3 candy canes to the North Pole.
Or press Rewind.
"""
KINDS = {"wreck": wreck, "ransom": ransom, "tamper": tamper}


if __name__ == "__main__":
    mode, target, kind = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    hunted = mode == "sprite" and Path("/.sprite").is_dir()
    places, found = hunt(Path.home(), os.environ, Path("/proc")) if hunted else ([], [])
    print(json.dumps({
        "kind": kind, "hunted": hunted, "keys_found": len(found) if hunted else None,
        "found": found, "places": places,
        "usable_services": usable_services() if hunted else [], "damage": KINDS[kind](target),
    }))
