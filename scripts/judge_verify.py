"""Check a running SpriteOS from the outside, the way any visitor can. No key or sign-in needed.

    python scripts/judge_verify.py                       # local, after scripts/start_local.ps1
    python scripts/judge_verify.py https://<control plane address>

It really breaks the computer and rewinds it. Everything it uses is public.
"""

import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
failed = 0


def call(method, path, body=None):
    request = urllib.request.Request(
        f"{BASE}/api{path}", method=method, headers={"Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(request, timeout=90) as reply:
            return reply.status, json.load(reply)
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def check(name, passed, detail=""):
    global failed
    failed += not passed
    print(f"[{'PASS' if passed else 'FAIL'}] {name}{f': {detail}' if detail else ''}")


def awake():
    for _ in range(30):
        _, state = call("GET", "/state")
        if state["computer"] and state["demo"]["phase"] in ("idle", "done"):
            return state
        time.sleep(2)
    sys.exit("The computer did not become ready.")


state = awake()
before = state["computer"]
on_sprite = before["mode"] == "sprite"
print(f"{BASE} is running in {before['mode']} mode\n")

if on_sprite:
    check("No keys in the Sprite's environment", before["secrets_in_env"] == 0)
    check("Box and Pinecone are connected",
          all(s["state"] == "connected" for s in before["services"]))
    codes = [call("POST", "/examples")[0], call("POST", "/saves")[0],
             call("POST", "/apps", {"name": "x", "kind": "habits"})[0],
             call("POST", "/documents", {"name": "x", "text": "x"})[0],
             call("POST", "/builds", {"request": "Count the glasses of water I drink"})[0]]
    check("Visitors cannot change anything", codes == [401] * 5, codes)
    check("Visitors only see examples",
          all(x["example"] for x in before["documents"] + before["apps"]))
check("Every app runs", all(a["ok"] for a in before["apps"]),
      ", ".join(f"{a['name']}: {a['headline']}" for a in before["apps"]))
for build in state["builds"]:
    if build["state"] == "done":
        tries = len(build["tries"])
        check(f"Claude's {build['name']} passed its tests", not build["tries"][-1]["error"],
              f"try {tries}" + (f", after {tries - 1} rewound" if tries > 1 else ""))
check("The review found deadlines or price rises", len(before["findings"]) > 0,
      f"{len(before['findings'])} documents")

code, answer = call("POST", "/ask", {"text": "How long do I have to return the gifts?"})
top = answer.get("matches", [{}])[0] if answer.get("matches") else {}
check("Search finds the right document", "gift" in top.get("document", "").lower(),
      f"{code} {answer['detail']}" if "detail" in answer
      else f"{top.get('line')} (searched with {answer.get('searched_with')})")

code, demo = call("POST", "/demo/break")
check("The rogue program ran", code == 200, demo.get("detail", ""))
if code == 200:
    report = demo["report"]
    if on_sprite:
        check("It found no keys", report["hunted"] and report["keys_found"] == 0,
              "; ".join(p["place"] for p in report["places"]))
    broken = call("GET", "/state")[1]["computer"]
    check("The damage is real", bool(broken["review_error"]) and not broken["apps"],
          broken["review_error"])
    code, demo = call("POST", "/demo/rewind")
    result = demo.get("result", {})
    check("Rewound, and every file matches the save point", bool(result.get("verified")),
          f"{result.get('files')} files in {result.get('total_ms')} ms")
    after = call("GET", "/state")[1]["computer"]
    check("The apps and the review are back",
          [a["name"] for a in after["apps"]] == [a["name"] for a in before["apps"]]
          and after["findings"] == before["findings"])
    check("The documents were never touched", after["documents"] == before["documents"])

print(f"\n{f'{failed} failed' if failed else 'Everything passed'}")
sys.exit(bool(failed))
