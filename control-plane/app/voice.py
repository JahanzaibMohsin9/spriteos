"""What is read aloud: the most urgent things on the page, in a few sentences a person would say.

Making speech takes seconds and costs credit, so the same words are only ever made once.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

ALOUD = 2
_KEEP = 8
_COMPANY = re.compile(r"[,.]?\s+(?:LLC|Inc|Ltd|GmbH|Corp)\.?$", re.I)


class Voice:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def _file(self, text: str) -> Path:
        return self._folder / f"{hashlib.sha256(text.encode()).hexdigest()[:24]}.mp3"

    def known(self, text: str) -> bytes | None:
        file = self._file(text)
        return file.read_bytes() if file.exists() else None

    def keep(self, text: str, audio: bytes) -> bytes:
        self._file(text).write_bytes(audio)
        for old in sorted(self._folder.glob("*.mp3"), key=lambda f: -f.stat().st_mtime_ns)[_KEEP:]:
            old.unlink(missing_ok=True)
        return audio


def _spoken(fact: dict) -> str:
    if fact["kind"] == "rise":
        return f"up {fact['percent']:g} percent"
    if fact["kind"] == "date":
        due = date.fromisoformat(fact["due"])
        return f"{fact['label'].lower()} {due.day} {due:%B}"
    return "with a hidden instruction, ignored"


def briefing(findings: list[dict]) -> str:
    """Findings come most urgent first. Someone who wrote twice is named once."""
    if not findings:
        return "Nothing in your documents needs a decision right now."
    by_sender: dict[str, dict] = {}
    for finding in findings:
        by_sender.setdefault(finding["who"], finding)
    first = list(by_sender.items())[:ALOUD]
    count = len(findings)
    said = "One document needs a look." if count == 1 else f"{count} documents need a look."
    if count > len(first):
        said += " The most urgent:"
    return " ".join([said, *(
        f"{_COMPANY.sub('', who.split(' (')[0])}: {', '.join(_spoken(f) for f in finding['facts'])}."
        for who, finding in first)])[:600]
