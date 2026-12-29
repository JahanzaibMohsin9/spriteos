"""Counts down to dates. Add one with its date, such as "Passport expires 2027-03-01"."""

import json
import re
import sys
from datetime import date
from pathlib import Path

NAME = "__NAME__"
DATA = Path(__file__).with_suffix(".json")
DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")


def load():
    return json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"items": []}


def wait(days):
    if days < 0:
        return f"{-days} day{'s' * (days != -1)} ago"
    return "today" if days == 0 else "tomorrow" if days == 1 else f"{days}\u00a0days"


def main(action="show", value=""):
    data = load()
    if action == "add" and value.strip():
        found = DATE.search(value)
        try:
            due = date.fromisoformat(found.group(1))
        except (AttributeError, ValueError):
            sys.exit('Include a date, such as "Passport expires 2027-03-01".')
        text = DATE.sub("", value).strip(" ,-:")
        data["items"].append({"text": text[:80] or "Date", "due": due.isoformat()})
        data["items"].sort(key=lambda i: i["due"])
    elif action == "remove":
        del data["items"][int(value)]
    if action != "show":
        DATA.write_text(json.dumps(data), "utf-8")
    rows = [(i, (date.fromisoformat(i["due"]) - date.today()).days) for i in data["items"]]
    coming = [(i, days) for i, days in rows if days >= 0]
    return {
        "name": NAME, "kind": "countdown", "add_hint": "Dentist 2027-02-11",
        "headline": f"{coming[0][0]['text']}: {wait(coming[0][1])}" if coming else "Nothing coming up",
        "rows": [{"text": i["text"], "value": wait(days), "alert": 0 <= days <= 7}
                 for i, days in rows],
    }


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])))
