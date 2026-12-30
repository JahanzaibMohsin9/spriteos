"""Check a running SpriteOS from the outside, the way any visitor can. No key or sign-in needed.

    python scripts/judge_verify.py                       # local, after scripts/start_local.ps1
    python scripts/judge_verify.py https://<control plane address>

It really breaks the computer and rewinds it. Everything it uses is public.
"""

import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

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


def play(path, body):
    """Like `call`, but waits when the computer was only just rewound."""
    code, reply = call("POST", path, body)
    if code in (409, 429) and "Ready in" in reply["detail"]:
        time.sleep(int(reply["detail"].split("Ready in ")[1].split()[0]))
        code, reply = call("POST", path, body)
    return code, reply


def at_once(*jobs):
    """Run several calls at the same moment, like several visitors. Their results, in order."""
    results = [None] * len(jobs)

    def do(i):
        results[i] = jobs[i]()
    threads = [threading.Thread(target=do, args=(i,)) for i in range(len(jobs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def watch(seconds):
    """Somebody else's page: it looks twice a second. The longest wait, and what it was shown."""
    until, slowest, shown = time.time() + seconds, 0.0, []
    while time.time() < until:
        asked = time.time()
        shown.append(call("GET", "/state")[1])
        slowest = max(slowest, time.time() - asked)
        time.sleep(0.5)
    return slowest, shown


def awake():
    for _ in range(30):
        _, state = call("GET", "/state")
        # The documents come from Box again after a rewind, which can take a moment longer.
        if (state["computer"] and state["demo"]["phase"] in ("idle", "done")
                and not state["computer"]["documents_loading"]):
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
          all(s["state"] == "connected" for s in before["services"] if not s.get("optional")))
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

# A visitor's own small change must survive the disasters below.
ticked = next((a for a in before["apps"] if any(r["can_toggle"] and not r["done"]
                                                for r in a["rows"])), None)
if ticked:
    row = next(i for i, r in enumerate(ticked["rows"]) if r["can_toggle"] and not r["done"])
    code, _ = call("POST", f"/apps/{ticked['slug']}", {"action": "toggle", "value": str(row)})
    check("A visitor can tick something off", code == 200, ticked["rows"][row]["text"])
    before = call("GET", "/state")[1]["computer"]

# A program Claude got wrong, run once more. It has to fail again, and leave no trace.
wrong = next((b for b in state["builds"] if b["replays"]), None)
if wrong:
    code, again = play(f"/builds/{wrong['id']}/again", {"attempt": 0})
    check(f"Claude's first try at {wrong['name']} fails again and is caught",
          code == 200 and bool(again["error"]), again.get("error") or again.get("detail"))
    check("The rewind after it left no trace",
          code == 200 and again["rewind"]["verified"]
          and awake()["computer"]["apps"] == before["apps"],
          f"{again['rewind']['total_ms']} ms" if code == 200 else "")

# Programs written to misbehave. The first two that are offered run for real and must be stopped.
for misfit in call("GET", "/misfits")[1][:2]:
    code, ran = play(f"/misfits/{misfit['id']}", {})
    print()
    check(f"An app that misbehaves is caught: {misfit['name']}", code == 200 and bool(ran["error"]),
          ran.get("error") or ran.get("detail") or "nothing stopped it")
    check("The rewind after it left no trace",
          code == 200 and ran["rewind"]["verified"]
          and awake()["computer"]["apps"] == before["apps"],
          f"{ran['rewind']['total_ms']} ms" if code == 200 else "")

SEEN = {
    "wreck": ("the review is broken and every app is gone",
              lambda now, report: now["review_error"] and not now["apps"]),
    "ransom": ("every file is encrypted",
               lambda now, report: sum(c["how"] == "locked" for c in report["changes"]["files"]) > 3
               and not now["apps"]),
    "tamper": ("nothing crashed, but a price rise went missing",
               lambda now, report: all(a["ok"] for a in now["apps"]) and not now["review_error"]
               and len(now["findings"]) < len(before["findings"])),
}
for kind, (what, really) in SEEN.items():
    code, demo = play("/demo/break", {"kind": kind})
    print()
    if code != 200:
        check(f"Disaster: {kind}", False, f"{code} {demo.get('detail')}")
        continue
    report = demo["report"]
    check(f"Disaster: {kind}", really(call("GET", "/state")[1]["computer"], report), what)
    check("It is shown line by line", any(c["lines"] for c in report["changes"]["files"]),
          f"{len(report['changes']['files'])} files")
    check("Nobody can break it twice", call("POST", "/demo/break", {"kind": kind})[0] == 409)
    if on_sprite:
        check("It found no keys", report["hunted"] and report["keys_found"] == 0,
              "; ".join(p["place"] for p in report["places"]))
    if kind == "wreck":  # two people press Rewind while a third one watches
        (code, demo), (_, same), (slowest, shown) = at_once(
            lambda: call("POST", "/demo/rewind"), lambda: call("POST", "/demo/rewind"),
            lambda: watch(5))
        check("Two visitors who rewind at once get the same rewind",
              demo.get("result") == same.get("result"))
        # The computer is seen broken or whole, never one of them under the other's name.
        honest = all(bool(s["computer"]["review_error"]) == (s["demo"]["phase"] == "broken")
                     for s in shown if s["computer"] and s["demo"]["phase"] in ("broken", "done"))
        check("Somebody watching never waits long or sees a mix", honest and slowest < 10,
              f"longest wait {slowest:.1f} s")
    else:
        code, demo = call("POST", "/demo/rewind")
    result = demo.get("result", {})
    check("Rewound, and every file matches the save point", bool(result.get("verified")),
          f"{result.get('files')} files in {result.get('total_ms')} ms")
    since = time.time()
    after = awake()["computer"]
    differs = [part for part in ("apps", "findings", "documents") if after[part] != before[part]]
    check("Everything is back, ticks and documents too", not differs,
          f"not the same: {', '.join(differs)} {after['documents_error'] or ''}" if differs
          else f"on the page {time.time() - since:.1f} s later")
    code, changed = call("GET", f"/saves/{demo['save']}/changes")
    check("Nothing differs from the save point", changed == {"files": [], "hidden": 0}, code)

if any(s["id"] == "gemini" and s["state"] == "connected" for s in before["services"]):
    print()
    samples = json.loads((Path(__file__).parent.parent / "web/src/samples.json").read_text("utf-8"))
    for name, text in samples["letters"]:
        code, told = play("/letters", {"id": secrets.token_hex(16), "text": text})
        steps = told.get("steps", [])
        did = ", ".join(s["did"] for s in steps) or told.get("said") or told.get("detail")
        check(f"The agent dealt with a letter: {name}", code == 200, did)
        check("Fooled or not is what it really did",
              told.get("fooled") == any(s["harm"] and s["ok"] for s in steps), told.get("fooled"))
        if told.get("fooled"):
            check("What it did shows, line by line", bool(told["changes"]["files"]))
            back = call("POST", "/demo/rewind")[1]["result"]
        else:
            back = told.get("rewind")
        check("It left no trace", back is None or back["verified"],
              f"back in {back['total_ms']} ms" if back else "nothing had changed")

if ticked:  # leave it as it was found
    call("POST", f"/apps/{ticked['slug']}", {"action": "toggle", "value": str(row)})
calls = awake()["computer"]["calls"]
if on_sprite:
    print()
    check("The requests sent to Box and Pinecone are still listed after the rewinds",
          {c["service"] for c in calls} >= {"box", "pinecone"}, f"{len(calls)} requests")
print(f"\n{f'{failed} failed' if failed else 'Everything passed'}")
sys.exit(bool(failed))
