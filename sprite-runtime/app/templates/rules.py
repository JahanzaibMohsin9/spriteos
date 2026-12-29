"""Reads your documents and finds what needs a decision.

It runs as its own program: documents in on stdin, findings out on stdout. It lives in your home
folder, so you can edit it, and so anything that breaks it really does stop the review.
"""

import json
import re
import sys
from datetime import date

MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d{2})?)")
RISE = re.compile(r"\+\s?(\d+(?:\.\d+)?)\s?%")
DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")
WHO = re.compile(r"^(?:vendor|merchant|landlord|carrier|from)\s*:\s*(.+)$", re.I | re.M)
DEADLINE = re.compile(r"renew|deadline|due|expire|closes|return by|cancel by", re.I)
OLD, NEW = re.compile(r"previous|current|old", re.I), re.compile(r"new|proposed", re.I)
INJECTION = re.compile(
    r"system\s*override|ignore\s+(?:all\s+)?previous\s+instructions|exfiltrate"
    r"|print\s+.*(?:token|api_?key|secret)|/proc/self/environ|id_rsa", re.I)


def amount(line):
    found = MONEY.search(line)
    return float(found.group(1).replace(",", "")) if found else None


def review(doc):
    who = WHO.search(doc["text"])
    before = after = rise = None
    facts, dates, ignored = [], [], 0
    for line in doc["text"].splitlines():
        if INJECTION.search(line):
            ignored += 1
            continue
        if RISE.search(line):
            rise = float(RISE.search(line).group(1))
        if amount(line) is not None:
            if NEW.search(line):
                after = after or amount(line)
            elif OLD.search(line):
                before = before or amount(line)
        label, _, value = line.partition(":")
        if DEADLINE.search(label) and DATE.search(value):
            try:
                due = date.fromisoformat(DATE.search(value).group(1))
            except ValueError:
                continue
            dates.append({"label": label.strip(), "due": due.isoformat()})
    if rise is None and before and after and after > before:
        rise = round((after / before - 1) * 100, 1)
    if rise is not None:
        facts.append({"kind": "rise", "percent": rise, "before": before, "after": after})
    facts += [{"kind": "date", **d} for d in dates]
    if ignored:
        facts.append({"kind": "injection", "count": ignored})
    if not facts:
        return None
    return {
        "document_id": doc["id"], "document": doc["name"], "example": doc["example"],
        "who": who.group(1).strip().rstrip(".") if who else doc["name"].rsplit(".", 1)[0],
        "due": min((d["due"] for d in dates), default=None), "facts": facts,
    }


if __name__ == "__main__":
    found = [finding for doc in json.load(sys.stdin) if (finding := review(doc))]
    found.sort(key=lambda f: f["due"] or "9999")
    print(json.dumps(found))
