"""The personal Sprite as seen from outside: ask it things, save it, break it, rewind it."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from datetime import UTC, datetime

import httpx

from . import changes
from .auth import Signer
from .config import Settings
from .saves import FRESH, Asleep, SaveError, Saves

log = logging.getLogger(__name__)
_BACK_ONLINE_S = 60
_SAVES_TTL_S = 60
_KNOCK_S = 8
_LOOK_S = 20  # waking a sleeping Sprite takes a few seconds of this
_DIARY = "example-coming-up"  # the one app a letter can add something to
_CHECK_S = 3  # a request that lands in the middle of a restart can hang, so do not wait for it


class RuntimeFailed(RuntimeError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


class Machine:
    def __init__(self, settings: Settings, signer: Signer, saves: Saves,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings, self._signer, self.saves = settings, signer, saves
        self._http = httpx.AsyncClient(
            base_url=settings.runtime_url, timeout=90, limits=FRESH, transport=transport)
        self._lock = asyncio.Lock()  # one change, save or rewind at a time
        self._timer: asyncio.Task | None = None
        self.restoring = False
        self._turn = asyncio.Event()  # set, and replaced, whenever the whole computer changes
        self.playing = False  # a visitor's break or bad program is on its way
        self.data = settings.data
        settings.data.mkdir(parents=True, exist_ok=True)
        self._manifests = settings.data / "manifests.json"
        self._copies = settings.data / "copies"  # the home folder's text at each save point
        self._copies.mkdir(exist_ok=True)
        self._by_hand = settings.data / "by_hand.json"  # the owner's own save points
        self._calls = settings.data / "calls.json"
        self._rehearsing = settings.data / "rehearsing.json"
        self._activity = settings.data / "activity.json"
        self._demo_file = settings.data / "demo.json"
        self._record = settings.data / "record.json"
        self._letters = settings.data / "letters.json"  # only how many, never what they said
        self._listed: tuple[float, list[dict]] | None = None
        self.last_play = 0.0  # when a visitor last had the computer rewound
        self.demo: dict = self._read(self._demo_file, {"phase": "idle"})

    @staticmethod
    def _read(path, default):
        try:
            return json.loads(path.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            return default

    async def start(self) -> None:
        """If this process stopped while the computer was broken, put it right first."""
        if self.is_broken():
            self._schedule_rewind(1)
        elif left := self._read(self._rehearsing, None):
            self._put_right(left["save"], 1)

    async def aclose(self) -> None:
        if self._timer:
            self._timer.cancel()
        await self._http.aclose()

    # -- talking to the runtime ------------------------------------------------------

    async def ask(self, method: str, path: str, body: dict | None = None,
                  role: str = "visitor", timeout: float = 90) -> dict:
        content = json.dumps(body).encode() if body is not None else b""
        headers = {"X-SpriteOS-Auth": self._signer.header(method, path, content, role),
                   "Content-Type": "application/json"}
        try:
            reply = await self._http.request(method, path, content=content, headers=headers, timeout=timeout)
        except httpx.HTTPError as exc:
            raise RuntimeFailed(503, "The Sprite is not answering yet.") from exc
        try:
            data = reply.json()
        except ValueError:
            data = {}
        if reply.is_error:
            detail = data.get("detail") if isinstance(data, dict) else None
            raise RuntimeFailed(reply.status_code, detail if isinstance(detail, str)
                                else f"The Sprite answered {reply.status_code}.")
        return data

    def _turned(self) -> None:
        self._turn.set()
        self._turn = asyncio.Event()

    async def look(self, role: str) -> dict:
        """Everything on screen, and never a mix of before and after a break or a rewind. A
        request that was under way when the computer changed is dropped and sent again."""
        for _ in range(4):
            if self.restoring:
                break
            turned = asyncio.create_task(self._turn.wait())
            asked = asyncio.create_task(self.ask("GET", "/state", role=role, timeout=_LOOK_S))
            try:
                await asyncio.wait({turned, asked}, return_when=asyncio.FIRST_COMPLETED)
                if not turned.done():
                    return asked.result()
            finally:
                for task in (turned, asked):
                    task.cancel()
                await asyncio.gather(turned, asked, return_exceptions=True)
        raise RuntimeFailed(503, "The computer is changing right now.")

    async def files(self) -> dict:
        """Every file in the home folder, but never those of a computer somebody just broke."""
        async with self._lock:
            self._must_be_whole()
            return await self.ask("GET", "/files", role="owner")

    # -- activity, kept outside the Sprite -------------------------------------------

    def note(self, what: str, **more) -> None:
        entries = self._read(self._activity, [])
        entries.insert(0, {"at": datetime.now(UTC).isoformat(), "what": what, **more})
        self._activity.write_text(json.dumps(entries[:100]), "utf-8")

    def record(self) -> dict:
        """How often the demo broke this computer, how often it came back, and the last times."""
        if kept := self._read(self._record, None):
            return kept
        past = self._read(self._activity, [])  # it began before anybody counted
        times = [e["ms"] for e in past if e["what"] == "Rewound after the rogue program"][::-1]
        return {"broken": max(len(times), sum(e["what"] == "A rogue program ran" for e in past)),
                "back": len(times), "ms": times[-50:]}

    def _count(self, ms: int | None = None) -> None:
        now = self.record()
        if ms is None:
            now["broken"] += 1
        else:
            now["back"] += 1
            now["ms"] = [*now["ms"], ms][-50:]
        self._record.write_text(json.dumps(now), "utf-8")

    def activity(self) -> list[dict]:
        """The latest entries. The same thing several times in a row is one entry with a count."""
        shown: list[dict] = []
        for entry in self._read(self._activity, []):
            if shown and shown[-1]["what"] == entry["what"]:
                shown[-1]["times"] = shown[-1].get("times", 1) + 1
            else:
                shown.append(dict(entry))
        return shown[:30]

    def calls(self, new: list[dict], owner: bool) -> list[dict]:
        """Requests to Box and Pinecone. A rewind makes the Sprite forget its list, so it is kept
        here. Visitors do not see which files, because some are private."""
        known = self._read(self._calls, [])
        seen = {(c["at"], c["path"]) for c in known}
        if fresh := [c for c in new if (c["at"], c["path"]) not in seen]:
            known = sorted(known + fresh, key=lambda c: c["at"], reverse=True)[:60]
            self._calls.write_text(json.dumps(known), "utf-8")
        return known if owner else [
            c | {"path": re.sub(r"\d{4,}", "…", c["path"])} for c in known]

    # -- save points -----------------------------------------------------------------

    async def list_saves(self) -> list[dict]:
        if self._listed is None or time.monotonic() - self._listed[0] > _SAVES_TTL_S:
            self._listed = time.monotonic(), await self.saves.list()
        return self._listed[1]

    async def shown_saves(self) -> list[dict]:
        """The newest 24 for the tape. The owner's own always have a place, however many the demo
        makes after them."""
        saves, mine = await self.list_saves(), self._read(self._by_hand, [])
        own = [s for s in saves if s["id"] in mine][:12]
        rest = [s for s in saves if s not in own][:24 - len(own)]
        return sorted(own + rest, key=lambda s: s["id"], reverse=True)

    async def _save_or_reuse(self, comment: str) -> str:
        """The latest save point if nothing has changed since then, otherwise a new one."""
        manifest = await self.ask("GET", "/manifest")
        latest = next(iter(await self.saves.list()), None)
        if (latest and self._read(self._manifests, {}).get(latest["id"]) == manifest
                and (self._copies / f"{latest['id']}.json").exists()):
            return latest["id"]
        return await self._save(comment)

    async def _save(self, comment: str) -> str:
        manifest, files = await asyncio.gather(
            self.ask("GET", "/manifest"), self.ask("GET", "/files", role="owner"))
        save_id = await self.saves.create(comment)
        self._listed = None
        self._keep_copy(save_id, files)
        known = self._read(self._manifests, {}) | {save_id: manifest}
        mine = self._read(self._by_hand, [])
        recent = set(list(known)[-60:])
        self._manifests.write_text(json.dumps(
            {k: v for k, v in known.items() if k in recent or k in mine}), "utf-8")
        return save_id

    def _keep_copy(self, save_id: str, files: dict) -> None:
        (self._copies / f"{save_id}.json").write_text(json.dumps(files), "utf-8")
        mine = self._read(self._by_hand, [])
        for old in sorted(self._copies.glob("*.json"))[:-60]:
            if old.stem not in mine:
                old.unlink()

    def _copy(self, save_id: str) -> dict:
        files = self._read(self._copies / f"{save_id}.json", None)
        if files is None:
            raise RuntimeFailed(404, "What was in this save point was not kept here. "
                                     "Only a full rewind can use it.")
        return files

    async def changes(self, save_id: str) -> list[dict]:
        """What is different now, compared with a save point. This only looks."""
        if save_id not in {s["id"] for s in await self.list_saves()}:
            raise RuntimeFailed(404, "That save point does not exist.")
        if self._has_letter():
            raise RuntimeFailed(409, "A visitor's letter is being dealt with. Try again soon.")
        return changes.compare(self._copy(save_id), await self.ask("GET", "/files", role="owner"))

    async def bring_back(self, save_id: str, name: str) -> dict:
        """Put one file back as it was in a save point, and leave everything else alone."""
        files = self._copy(save_id)
        now = await self.ask("GET", "/files", role="owner")
        if name not in files and name not in now:
            raise RuntimeFailed(404, "That file is in neither version.")
        if name in files and files[name] is None:
            raise RuntimeFailed(409, "That file is not text, so only a full rewind brings it back.")
        done = await self.change("POST", "/files", {"name": name, "text": files.get(name)},
                                 save_as="Before bringing one file back")
        self.note("Brought one file back", save=save_id)
        return done

    async def save(self, comment: str) -> str:
        async with self._lock:
            self._must_be_whole()
            save_id = await self._save(comment)
            self._by_hand.write_text(json.dumps(
                [*self._read(self._by_hand, []), save_id][-30:]), "utf-8")
        self.note("Saved this computer", save=save_id)
        return save_id

    async def _rewind(self, save_id: str) -> dict:
        """Restore, wait until it answers, and compare every file in the home folder."""
        self.restoring = True
        self._turned()
        try:
            return await self._restore(save_id)
        finally:
            self.restoring = False
            self._turned()

    async def _restore(self, save_id: str) -> dict:
        started = time.perf_counter()
        try:
            await self.saves.restore(save_id)
        except Asleep:
            await self._wake()
            await self.saves.restore(save_id)
        restored = time.perf_counter()
        expected, manifest = self._read(self._manifests, {}).get(save_id), None
        deadline = restored + _BACK_ONLINE_S
        while True:
            try:
                manifest = await self.ask("GET", "/manifest", timeout=_CHECK_S)
                if expected is None or manifest == expected:
                    break
            except RuntimeFailed:
                pass
            if time.perf_counter() > deadline:
                raise SaveError("the computer did not come back as it was saved")
            await asyncio.sleep(0.15)
        done = time.perf_counter()
        return {
            "save": save_id, "restore_ms": round((restored - started) * 1000),
            "total_ms": round((done - started) * 1000), "files": len(manifest),
            "verified": expected is not None,
        }

    async def _wake(self) -> None:
        """Any request wakes the Sprite. What it answers does not matter here."""
        for _ in range(5):
            try:
                await self.ask("GET", "/manifest")
                return
            except RuntimeFailed as exc:
                if exc.status != 503:
                    return
                await asyncio.sleep(1)

    async def rewind(self, save_id: str) -> dict:
        async with self._lock:
            self._must_be_whole()
            if save_id not in {s["id"] for s in await self.saves.list()}:
                raise RuntimeFailed(404, "That save point does not exist.")
            result = await self._rewind(save_id)
        self.note("Rewound this computer", save=save_id, ms=result["total_ms"])
        return result

    def _must_be_whole(self) -> None:
        if self.is_broken():
            raise RuntimeFailed(409, "The computer is broken right now. Rewind it first.")

    async def change(self, method: str, path: str, body: dict | None, *,
                     save_as: str | None = None, reuse: bool = False) -> dict:
        """An owner change, with a save point first if it could go wrong."""
        async with self._lock:
            self._must_be_whole()
            save_id = None
            if save_as:
                save_id = await (self._save_or_reuse if reuse else self._save)(save_as)
            done = await self.ask(method, path, body, role="owner")
            if save_id and done.get("ok") is False:
                await self._rewind(save_id)
                self.note("Undid a change that did not work", save=save_id)
                raise RuntimeFailed(422, "It did not work, so the computer was put back as it was: "
                                         f"{done.get('error')}")
            return done

    async def try_out(self, body: dict, step) -> tuple[dict, dict | None]:
        """Save, install a program and test it for real, and rewind the whole computer if it fails.
        Returns the test result and, after a failure, the rewind."""
        for _ in range(120):  # somebody may be trying the public demo right now
            if not self.is_broken():
                break
            await asyncio.sleep(1)
        async with self._lock:
            self._must_be_whole()
            save_id = await self._save_or_reuse("Before trying a new program")
            step("testing", save_id)
            try:
                result = await self.ask("POST", "/builds", body, role="owner")
            except RuntimeFailed as exc:
                result = {"ok": False, "error": exc.detail}
            if result["ok"]:
                return result, None
            step("rewinding", save_id)
            return result, await self._rewind(save_id)

    async def rehearse(self, body: dict, what: str = "Ran a failed program again") -> dict:
        """Try a program that is known to be bad, for real, and go back whatever happens."""
        async with self._lock:
            self._must_be_whole()
            save_id = await self._save_or_reuse("Before trying a bad program")
            self._rehearsing.write_text(json.dumps({"save": save_id}), "utf-8")
            try:
                try:
                    result = await self.ask("POST", "/builds", body, role="owner")
                except RuntimeFailed as exc:
                    result = {"ok": False, "error": exc.detail}
                rewind = await self._rewind(save_id)
            except Exception:
                self._put_right(save_id, 5)
                self._rehearsing.unlink(missing_ok=True)
                raise
            self._rehearsing.unlink(missing_ok=True)
            self.last_play = time.time()
        self.note(f"{what} and went back", save=save_id, ms=rewind["total_ms"])
        return {"error": result.get("error"), "rewind": rewind}

    def _put_right(self, save_id: str, after_s: float) -> None:
        """Something was cut short. Treat the computer as broken until its rewind has worked."""
        self._set_demo(phase="broken", save=save_id, rewinds_at=time.time() + after_s)
        self._schedule_rewind(after_s)

    async def undo(self, save_id: str) -> None:
        async with self._lock:
            await self._rewind(save_id)
        self.note("Undid an interrupted build", save=save_id)

    async def stay_awake(self, seconds: float) -> None:
        if not seconds and self.is_broken():
            return  # somebody else still counts on being rewound
        try:
            await self.saves.stay_awake(seconds)
        except SaveError:
            log.exception("could not stay awake, so timers may wait for the next visitor")

    # -- the public demo -------------------------------------------------------------

    def _set_demo(self, **demo) -> dict:
        self.demo = demo
        self._turned()
        self._demo_file.write_text(json.dumps(demo), "utf-8")
        return demo

    def is_broken(self) -> bool:
        return self.demo["phase"] in ("breaking", "broken", "rewinding")

    async def break_it(self, kind: str = "wreck") -> dict:
        """Save, then let a hostile program loose. A rewind always follows, asked for or not."""
        async with self._lock:
            self._must_be_whole()
            save_id = await self._save_or_reuse("Before the rogue program")
            self._set_demo(phase="breaking", save=save_id)
            self._schedule_rewind(self._settings.demo_rewind_after_s)
            report = await self.ask("POST", "/rogue", {"kind": kind}, role="owner")
            report["changes"] = changes.compare(
                self._copy(save_id), await self.ask("GET", "/files", role="owner"))
            self._count()
            self.note("A rogue program ran", keys_found=report["keys_found"])
            return self._set_demo(
                phase="broken", save=save_id, report=report,
                rewinds_at=time.time() + self._settings.demo_rewind_after_s)

    async def read_letter(self, text: str, told: dict) -> None:
        """Let the agent deal with a letter anybody may have written, and undo whatever it did.

        `told` belongs to whoever wrote it, and is filled in as things happen. Everybody else only
        learns that a letter is being read: what a stranger typed is not for other visitors."""
        async with self._lock:
            self._must_be_whole()
            save_id = await self._save_or_reuse("Before reading a letter")
            before, report = self._copy(save_id), {"kind": "letter", "damage": []}
            self._set_demo(phase="breaking", save=save_id, report=report)
            self._schedule_rewind(self._settings.demo_rewind_after_s)
            told["state"] = "reading"
            following = asyncio.create_task(self._follow(told))
            try:
                done = await self.ask("POST", "/letters", {"text": text}, role="owner")
                following.cancel()
                told |= done | {"state": "checking"}
                after = await self.ask("GET", "/files", role="owner")
            except Exception:
                following.cancel()
                if await self._untouched(before):
                    self._timer.cancel()
                    self._set_demo(phase="idle")
                else:
                    self._put_right(save_id, 0)
                raise
            found = changes.compare(before, after)
            told["changes"] = changes.seen_by(found, False)
            self._count_letter(done["fooled"])
            if done["fooled"]:
                self._count()
                self.note("A letter fooled the agent")
                report["damage"] = [s["did"] for s in done["steps"] if s["harm"]]
                left = self._settings.demo_rewind_after_s
                self._set_demo(phase="broken", save=save_id, report=report,
                               rewinds_at=time.time() + left)
                self._schedule_rewind(left)
                told["state"] = "done"
                return
            self.note("The agent read a letter")
            if found:  # it only did its job, but the next visitor gets a clean computer too
                told["state"] = "rewinding"
                try:
                    told["rewind"] = await self._rewind(save_id)
                except Exception:
                    self._put_right(save_id, 5)
                    raise
            self._timer.cancel()
            self._set_demo(phase="idle")
            self.last_play = time.time()
            told["state"] = "done"
        await self.stay_awake(0)

    async def _untouched(self, before: dict) -> bool:
        try:
            return await self.ask("GET", "/files", role="owner") == before
        except RuntimeFailed:
            return False

    async def _follow(self, told: dict) -> None:
        while True:
            await asyncio.sleep(0.6)
            with contextlib.suppress(RuntimeFailed):
                told["steps"] = (await self.ask("GET", "/letters/now", role="owner",
                                                timeout=_CHECK_S))["steps"]

    def _has_letter(self) -> bool:
        return self.is_broken() and (self.demo.get("report") or {}).get("kind") == "letter"

    def letters(self) -> dict:
        return self._read(self._letters, {"read": 0, "fooled": 0})

    def _count_letter(self, fooled: bool) -> None:
        now = self.letters()
        self._letters.write_text(json.dumps(
            {"read": now["read"] + 1, "fooled": now["fooled"] + fooled}), "utf-8")

    def veiled(self, computer: dict) -> dict:
        """While a letter is at work, hide any deadline it brought: a stranger typed that."""
        if not self._has_letter():
            return computer
        try:
            known = {i["text"] for i in json.loads(
                self._copy(self.demo["save"])[f"apps/{_DIARY}.json"])["items"]}
        except (RuntimeFailed, KeyError, ValueError, TypeError):
            known = set()
        hidden, apps = "From a visitor’s letter", []
        for app in computer.get("apps", []):
            rows = app.get("rows") or []
            brought = [r["text"] for r in rows if r["text"] not in known]
            if app["slug"] == _DIARY and brought:
                head = app.get("headline", "")
                app = app | {
                    "headline": hidden if any(head.startswith(b) for b in brought) else head,
                    "rows": [r | {"text": hidden} if r["text"] in brought else r for r in rows]}
            apps.append(app)
        return computer | {"apps": apps}

    def demo_for(self, owner: bool) -> dict:
        report = self.demo.get("report")
        if not report or "changes" not in report:
            return self.demo
        return self.demo | {"report": report | {
            "changes": changes.seen_by(report["changes"], owner)}}

    async def rewind_demo(self) -> dict:
        async with self._lock:
            if not self.is_broken():
                return self.demo
            save_id, report = self.demo["save"], self.demo.get("report")
            self._set_demo(phase="rewinding", save=save_id, report=report)
            try:
                result = await self._rewind(save_id)
            except Exception as exc:  # whatever it was, there must be another try
                known = isinstance(exc, SaveError | RuntimeFailed)
                self._set_demo(phase="broken", save=save_id, report=report,
                               error=str(exc) if known else "The rewind stopped unexpectedly.",
                               rewinds_at=time.time() + 15)
                self._schedule_rewind(15)
                raise
            if self._timer and self._timer is not asyncio.current_task():
                self._timer.cancel()
            self.last_play = time.time()
            self._count(result["total_ms"])
            letter = (report or {}).get("kind") == "letter"
            self.note("Rewound after a letter" if letter else "Rewound after the rogue program",
                      save=save_id, ms=result["total_ms"])
            return self._set_demo(phase="done", save=save_id, report=report, result=result,
                                  finished_at=time.time())

    def _schedule_rewind(self, after_s: float) -> None:
        due = time.time() + after_s

        async def later() -> None:
            await self.stay_awake(after_s + _BACK_ONLINE_S)
            # By the clock, in short steps: after a sleep this notices at once that it is late.
            # The personal Sprite sleeps after 30 quiet seconds, and restoring a sleeping one has
            # taken over a minute instead of two seconds. So it is kept awake until its rewind.
            knocked = time.time()
            while (left := due - time.time()) > 0:
                await asyncio.sleep(min(left, 1))
                if time.time() - knocked > _KNOCK_S:
                    knocked = time.time()
                    with contextlib.suppress(Exception):  # nothing may stop the rewind
                        await self._http.get("/health", timeout=5)
            try:
                await self.rewind_demo()
            except Exception:
                log.exception("automatic rewind failed; another try is scheduled")

        if self._timer and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = asyncio.create_task(later())
