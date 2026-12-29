"""What is read aloud: the most urgent things on the page, in a few sentences a person would say."""

from __future__ import annotations

from datetime import date

ALOUD = 3


def _spoken(fact: dict) -> str:
    if fact["kind"] == "rise":
        return f"up {fact['percent']:g} percent"
    if fact["kind"] == "date":
        due = date.fromisoformat(fact["due"])
        return f"{fact['label'].lower()} {due.day} {due:%B}"
    return "it had a hidden instruction in it, which was ignored"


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
        f"{who.split(' (')[0]}: {', '.join(_spoken(f) for f in finding['facts'])}."
        for who, finding in first)])[:600]
