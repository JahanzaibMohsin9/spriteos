"""A budget with a limit. Add what you spend, such as "Coffee grinder $215"."""

import json
import re
import sys
from pathlib import Path

NAME = "__NAME__"
DATA = Path(__file__).with_suffix(".json")
PRICE = re.compile(r"\$\s?([\d,]+(?:\.\d{1,2})?)")


def load():
    return json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"limit": 500, "items": []}


def money(value):
    return f"${value:,.2f}".removesuffix(".00")


def main(action="show", value=""):
    data = load()
    if action == "add" and value.strip():
        found = PRICE.search(value)
        if not found:
            sys.exit('Include a price, such as "Coffee grinder $215".')
        price, text = float(found.group(1).replace(",", "")), PRICE.sub("", value).strip(" ,-")
        if text.lower() == "limit":
            data["limit"] = price
        else:
            data["items"].append({"text": text[:80] or "Item", "price": price})
    elif action == "remove":
        del data["items"][int(value)]
    if action != "show":
        DATA.write_text(json.dumps(data), "utf-8")
    spent, limit = sum(i["price"] for i in data["items"]), data["limit"]
    left = limit - spent
    return {
        "name": NAME, "kind": "budget", "add_hint": "Socks $18, or limit $600",
        "headline": f"{money(left)} left" if left >= 0 else f"{money(-left)} over",
        "note": f"{money(spent)} of {money(limit)} spent",
        "progress": min(spent / limit, 1) if limit else None, "alert": left < 0,
        "rows": [{"text": i["text"], "value": money(i["price"])} for i in data["items"]],
    }


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])))
