"""What is different on the computer since a save point, file by file and line by line.

The text of every save point is kept here on the control plane, where no program on the personal
Sprite can touch it. So this still tells the truth after the computer has been tampered with.
"""

from __future__ import annotations

import difflib
import json

_MAX_LINES = 60


def _lines(name: str, text: str) -> list[str]:
    """An app saves its data on one line. Spread out, a change to it can be seen."""
    if name.endswith(".json"):
        try:
            text = json.dumps(json.loads(text), indent=1, ensure_ascii=False)
        except ValueError:
            pass
    return text.splitlines()


def _what(name: str) -> str:
    if name == "rules.py":
        return "Document review"
    folder, _, file = name.rpartition("/")
    stem, _, kind = file.partition(".")
    if folder != "apps":
        return file
    label = stem.removeprefix("example-").replace("-", " ").capitalize()
    return f"{label}, its data" if kind == "json" else label


def is_public(name: str) -> bool:
    return name in ("rules.py", "READ_ME.txt") or name.startswith("apps/example-")


def compare(before: dict[str, str | None], after: dict[str, str | None]) -> list[dict]:
    """Every file that differs. `lines` holds [mark, text] pairs: "+", "-" or " "."""
    found = []
    for name in sorted(before.keys() | after.keys(), key=lambda n: (n != "READ_ME.txt", n)):
        old, new = before.get(name, ""), after.get(name, "")
        locked = f"{name}.locked" in after and name not in after
        if name in before and name in after and old == new:
            continue
        if name.endswith(".locked") and name.removesuffix(".locked") in before:
            continue  # told together with the file it replaced
        how = ("locked" if locked else "added" if name not in before
               else "deleted" if name not in after else "changed")
        marked = [[line[0], line[1:]] for line in difflib.unified_diff(
            _lines(name, old or ""), _lines(name, new or ""), lineterm="", n=2)
            if not line.startswith(("---", "+++"))]
        marked = [["@", ""] if mark == "@" else [mark, text] for mark, text in marked]
        if marked and marked[0][0] == "@":
            marked = marked[1:]
        found.append({
            "name": name, "what": _what(name), "how": how, "public": is_public(name),
            "added": sum(m == "+" for m, _ in marked), "removed": sum(m == "-" for m, _ in marked),
            "lines": [[m, t[:300]] for m, t in marked[:_MAX_LINES]],
            "more": max(0, len(marked) - _MAX_LINES),
        })
    return found


def seen_by(changes: list[dict], owner: bool) -> dict:
    """Visitors see what happened to the examples, and only how much else there was."""
    shown = [c for c in changes if owner or c["public"]]
    return {"files": shown, "hidden": len(changes) - len(shown)}
