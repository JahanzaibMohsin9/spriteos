"""Record the live site for its stand-by copy. Everything is really done, as any visitor could.

    python scripts/record_standby.py https://<the control Sprite's address> [folder]

Only this file and the standard library are needed, so it can also run on a Sprite nearby.
It takes about three minutes, because the site lets everybody wait a moment between tries.
"""

import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITE = sys.argv[1].rstrip("/")
FOLDER = Path(sys.argv[2] if len(sys.argv) > 2 else "web/standby")
SAMPLES = json.loads((Path(__file__).resolve().parent.parent / "web/src/samples.json").read_text("utf-8"))


def call(method, path, body=None, raw=False):
    request = urllib.request.Request(
        f"{SITE}/api{path}", method=method, headers={"Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None))
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=100 if method == "POST" else 12) as reply:
                data = reply.read()
            return data if raw else json.loads(data)
        except urllib.error.HTTPError:
            raise
        except OSError:  # the connection dropped. What only looks can simply be asked again
            if method == "POST" and path not in ("/ask", "/speak") or attempt == 5:
                raise
            time.sleep(1)


def play(path, body=None):
    """Something only one visitor may do at a time. Returns how long it took, and the answer."""
    for _ in range(40):
        started = time.perf_counter()
        try:
            done = call("POST", path, body)
            return round((time.perf_counter() - started) * 1000), done
        except urllib.error.HTTPError as exc:
            if exc.code not in (409, 429):
                raise
            time.sleep(3)
        except OSError:  # it may have run without us seeing the answer, so do it again
            time.sleep(3)
    raise SystemExit(f"{path} was never free. Try again later.")


def whole_state():
    for _ in range(40):
        state = call("GET", "/state")
        if state["computer"] and not state["computer"]["documents_loading"] and not state["problem"]:
            return state
        time.sleep(1)
    raise SystemExit("The computer did not answer.")


def rewind(first):
    ms, done = play("/demo/rewind")
    first |= {"back_ms": (done.get("result") or {}).get("total_ms", ms), "done": done}


def letter(text):
    """Follow a letter the way the page does, with the moment each new thing was seen."""
    ident, frames, over = secrets.token_hex(16), [], threading.Event()
    started = time.perf_counter()

    def follow():
        while not over.is_set():
            time.sleep(0.4)
            try:
                told = call("GET", f"/letters/{ident}")
            except urllib.error.HTTPError:
                continue
            if not frames or frames[-1]["told"] != told:
                frames.append({"at": round((time.perf_counter() - started) * 1000), "told": told})

    follower = threading.Thread(target=follow)
    follower.start()
    try:
        ms, told = play("/letters", {"id": ident, "text": text})
    finally:
        over.set()
        follower.join()
    waited = round((time.perf_counter() - started) * 1000) - ms  # for somebody else's turn to end
    frames = [f | {"at": max(0, min(f["at"] - waited, ms))} for f in frames if f["told"] != told]
    frames.append({"at": ms, "told": told})
    recorded = {"ms": ms, "frames": frames}
    if told["fooled"]:
        recorded["broken"] = whole_state()
        rewind(recorded)
    return recorded


state = whole_state()
assert state["role"] == "visitor", "this records what everybody can see"
tape = {"made_at": round(time.time()), "state": state, "breaks": {}, "misfits": call("GET", "/misfits"),
        "let_loose": {}, "answers": {}, "sources": {}, "changes": {}, "again": {},
        "orders": None, "letters": {}}
for question in SAMPLES["questions"]["sprite"]:
    tape["answers"][question] = call("POST", "/ask", {"text": question})


def changes(save_id):
    try:
        return call("GET", f"/saves/{save_id}/changes")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:  # an old one, whose copy is not kept any more
            raise


slugs, saves = [a["slug"] for a in state["computer"]["apps"]], [s["id"] for s in state["saves"]]
with ThreadPoolExecutor(5) as several:
    tape["sources"] = dict(zip(slugs, several.map(
        lambda slug: call("GET", f"/apps/{slug}/source"), slugs)))
    tape["changes"] = {k: v for k, v in zip(saves, several.map(changes, saves)) if v}
print("looked around", flush=True)
for kind in ("wreck", "ransom", "tamper"):
    ms, demo = play("/demo/break", {"kind": kind})
    tape["breaks"][kind] = {"ms": ms, "demo": demo, "state": whole_state()}
    rewind(tape["breaks"][kind])
    print(kind, tape["breaks"][kind]["back_ms"], "ms", flush=True)
for misfit in tape["misfits"]:
    ms, outcome = play(f"/misfits/{misfit['id']}")
    tape["let_loose"][misfit["id"]] = {"ms": ms, "outcome": outcome}
    print(misfit["id"], flush=True)
for build in state["builds"]:
    for attempt in range(build.get("replays") or 0):
        ms, outcome = play(f"/builds/{build['id']}/again", {"attempt": attempt})
        tape["again"][f"{build['id']}/{attempt}"] = {"ms": ms, "outcome": outcome}
connected = {s["id"] for s in state["computer"]["services"] if s["state"] == "connected"}
if "gemini" in connected:
    tape["orders"] = call("GET", "/letters/orders")
    for name, text in SAMPLES["letters"]:
        tape["letters"][text] = letter(text)
        print(name, tape["letters"][text]["frames"][-1]["told"]["fooled"], flush=True)
FOLDER.mkdir(parents=True, exist_ok=True)
(FOLDER / "recording.json").write_text(json.dumps(tape, ensure_ascii=False), "utf-8")
if "deepgram" in connected:
    (FOLDER / "briefing.mp3").write_bytes(call("POST", "/speak", raw=True))
print("Recorded", (FOLDER / "recording.json").stat().st_size, "bytes")
