"""A habit tracker. Tick a habit once a day and it counts the days in a row."""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

NAME = "__NAME__"
DATA = Path(__file__).with_suffix(".json")


def load():
    return json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"habits": []}


def streak(days, today):
    day = today if today.isoformat() in days else today - timedelta(days=1)
    count = 0
    while day.isoformat() in days:
        count, day = count + 1, day - timedelta(days=1)
    return count


def main(action="show", value=""):
    data, today = load(), date.today()
    if action == "add" and value.strip():
        data["habits"].append({"name": value.strip()[:80], "days": []})
    elif action == "toggle":
        days = data["habits"][int(value)]["days"]
        days.remove(today.isoformat()) if today.isoformat() in days else days.append(today.isoformat())
    elif action == "remove":
        del data["habits"][int(value)]
    if action != "show":
        DATA.write_text(json.dumps(data), "utf-8")
    rows = []
    for habit in data["habits"]:
        run = streak(habit["days"], today)
        rows.append({
            "text": habit["name"], "done": today.isoformat() in habit["days"], "can_toggle": True,
            "value": f"{run} day{'s' * (run != 1)}" if run else "",
        })
    done = sum(row["done"] for row in rows)
    return {
        "name": NAME, "kind": "habits", "add_hint": "New habit",
        "headline": f"{done} of {len(rows)} done today" if rows else "No habits yet",
        "progress": done / len(rows) if rows else None, "rows": rows,
    }


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])))
