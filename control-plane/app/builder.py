"""Build an app from a sentence: plan, write, try it for real, rewind if it fails, learn, repeat."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Protocol

from . import misfits
from .machine import Machine, RuntimeFailed
from .saves import SaveError
from .writer import WriterError

log = logging.getLogger(__name__)
SHIPPED = Path(__file__).with_name("shipped")
TRIES = 3
CORRECTIONS = 2
_KEEP = 30
_BUSY = ("planning", "writing", "testing", "rewinding", "reviewing")


class Writer(Protocol):
    async def ready(self) -> bool: ...
    async def plan(self, request: str, given: dict) -> dict: ...
    async def write(self, request: str, given: dict, plan: dict, lessons: list[str],
                    failures: list[dict]) -> dict: ...
    async def review(self, request: str, given: dict, checks: list[dict]) -> dict: ...
    async def reply(self, document: dict, wish: str) -> dict: ...


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _is_on(page: str, text: str) -> bool:
    """Is this text on the page as a whole, so that 5 is not found in 35 or in 5.50?"""
    page, text = (" ".join(t.lower().split()) for t in (page, text))
    return bool(text) and re.search(
        rf"(?<!\w)(?<!\d[.,]){re.escape(text)}(?!\w)(?![.,]\d)", page) is not None


class Builder:
    def __init__(self, machine: Machine, writer: Writer) -> None:
        self._machine, self.writer = machine, writer
        self._file = machine.data / "builds.json"
        self._shipped = machine.data / "shipped.json"
        self._failed = machine.data / "failed"  # the code of each try that failed, per build
        self._failed.mkdir(exist_ok=True)
        self._builds: list[dict] = Machine._read(self._file, [])
        self._task: asyncio.Task | None = None

    def _keep(self) -> None:
        self._file.write_text(json.dumps(self._builds), "utf-8")

    async def start(self) -> None:
        """Stopped in the middle of a build? Undo what it was trying before anything else."""
        for build in self._builds:
            if build["state"] in _BUSY:
                if build["state"] in ("testing", "rewinding") and build.get("save"):
                    try:
                        await self._machine.undo(build["save"])
                    except (SaveError, RuntimeFailed):
                        log.exception("could not undo an interrupted build")
                self._set(build, "failed", error="The control plane restarted during this build.")

    async def aclose(self) -> None:
        if self._task:
            self._task.cancel()

    def seen_by(self, owner: bool) -> list[dict]:
        """Visitors see public builds, and of the lessons used only those a public build taught."""
        def replays(build: dict) -> dict:
            kept = 0 if build.get("change") else len(
                Machine._read(self._failed / f"{build['id']}.json", []))
            return build | {"replays": kept}
        if owner:
            return [replays(b) for b in self._builds]
        public = [b for b in self._builds if b["public"]]
        taught = {b["learned"] for b in public}
        return [replays(b) | {"lessons": [x for x in b["lessons"] if x in taught]} for b in public]

    @property
    def busy(self) -> bool:
        return any(b["state"] in _BUSY for b in self._builds)

    async def begin(self, request: str, slug: str | None, public: bool,
                    document_id: str | None = None) -> dict:
        if self.busy:
            raise RuntimeFailed(409, "One build at a time. The current one is not finished yet.")
        if not await self.writer.ready():
            raise RuntimeFailed(409, "Claude is not signed in on the control Sprite yet.")
        document = None
        if document_id and not slug:
            documents = (await self._machine.ask("GET", "/state", role="owner"))["documents"]
            document = next((d for d in documents if d["id"] == document_id), None)
            if document is None:
                raise RuntimeFailed(404, "That document is not there any more.")
            # The app will hold what the document says, so a private one makes a private app.
            public = public and document["example"]
        if self.busy:  # another request got here while those were being checked
            raise RuntimeFailed(409, "One build at a time. The current one is not finished yet.")
        build = {"id": secrets.token_hex(6), "request": request, "slug": slug, "name": None,
                 "document": document and document["name"],
                 "change": bool(slug), "state": "planning", "started": time.time(),
                 "public": slug.startswith("example-") if slug else public,
                 "checks": [], "lessons": [], "tries": [], "learned": None, "error": None}
        self._builds = [build, *self._builds][:_KEEP]
        self._keep()
        self._task = asyncio.create_task(self._run(build, document))
        return build

    def _set(self, build: dict, state: str, **more) -> None:
        build.update(state=state, **more)
        if state in ("done", "failed"):
            build["finished"] = time.time()
        self._keep()

    async def _run(self, build: dict, document: dict | None) -> None:
        try:
            await self._machine.stay_awake(600)
            await self._build(build, document)
        except (WriterError, RuntimeFailed, SaveError) as exc:
            self._set(build, "failed", error=str(exc))
        except Exception:
            log.exception("a build stopped unexpectedly")
            self._set(build, "failed", error="Something unexpected went wrong in the builder.")
        finally:
            await self._machine.stay_awake(0)

    async def _build(self, build: dict, document: dict | None) -> None:
        machine, request = self._machine, build["request"]
        given = {"document": document} if document else {}
        if slug := build["slug"]:
            code = (await machine.ask("GET", f"/apps/{slug}/source", role="owner"))["source"]
            apps = (await machine.ask("GET", "/state", role="owner"))["apps"]
            given = {"app": {"code": code, "view": next(a for a in apps if a["slug"] == slug)}}
        plan, build["lessons"] = await asyncio.gather(
            self.writer.plan(request, given), self._lessons(request))
        plan["name"] = " ".join(plan["name"].split())[:40] or "App"
        plan["checks"] = [c | {"value": c["value"][:200], "shows": c["shows"][:120]}
                          for c in plan["checks"][:8]]
        if not plan["checks"]:
            raise WriterError("Claude planned no checks, so there was nothing to test against.")
        build.update(name=plan["name"], checks=plan["checks"])

        failures: list[dict] = []
        codes: list[str] = []  # of each try that failed, empty where the test was what was wrong
        lesson, again = None, False
        while len(failures) < TRIES:
            await machine.stay_awake(600)
            started = time.time()
            if not again:
                self._set(build, "writing")
                wrote = await self.writer.write(request, given, plan, build["lessons"], failures)
                lesson = wrote.get("lesson") or lesson
            attempt = {"lines": wrote["code"].count("\n") + 1,
                       "write_s": round(time.time() - started, 1),
                       "passed": [], "error": None, "rewind": None, "same": again}
            build["tries"].append(attempt)

            def step(state: str, save: str, attempt=attempt) -> None:
                self._set(build, state, save=save)

            result, attempt["rewind"] = await machine.try_out({
                "name": plan["name"], "code": wrote["code"], "checks": plan["checks"],
                "slug": build["slug"], "example": build["public"]}, step)
            attempt.update(passed=result.get("passed", []), error=result.get("error"))
            if result["ok"]:
                if failures and lesson:
                    build["learned"] = await self._learn(request, lesson[:400])
                machine.note("Changed an app with Claude" if build["change"]
                             else "Built an app with Claude", tries=len(build["tries"]))
                self._set(build, "done", slug=result["slug"])
                return
            machine.note("Undid a build that failed its test", save=build["save"],
                         ms=attempt["rewind"]["total_ms"])
            attempt["corrected"] = await self._second_opinion(build, given, result.get("missed"))
            again = attempt["corrected"] is not None
            codes.append("" if again else wrote["code"])
            self._keep_failed(build["id"], codes)
            if not again:
                failures.append({"code": wrote["code"], "error": result["error"]})
        self._set(build, "failed", error=f"It still failed after {TRIES} tries. "
                                         "Nothing on the computer has changed.")

    async def _second_opinion(self, build: dict, given: dict, missed: dict | None) -> dict | None:
        """The test may be what is wrong. It is only corrected when a Claude that has seen neither
        the program nor its page works out, by itself, exactly what the program showed."""
        if not missed or sum(bool(t.get("corrected")) for t in build["tries"]) >= CORRECTIONS:
            return None
        self._set(build, "reviewing")
        check = build["checks"][missed["check"]]
        try:
            said = await self.writer.review(
                build["request"], given, build["checks"][:missed["check"] + 1])
        except WriterError:
            log.exception("no second opinion, so the test stands")
            return None
        shows = " ".join(said["shows"].split())[:120]
        if said["test_is_right"] or not _is_on(missed["shown"], shows):
            return None
        was, check["shows"] = check["shows"], shows
        return {"was": was, "shows": shows, "why": " ".join(said["why"].split())[:300]}

    async def forget(self, slug: str) -> None:
        """An app that is deleted takes what its builds taught along, unless another taught it too."""
        gone = {b["learned"] for b in self._builds if b["slug"] == slug and b["learned"]}
        for lesson in gone - {b["learned"] for b in self._builds if b["slug"] != slug}:
            try:
                await self._machine.ask("POST", "/lessons/forget", {"lesson": lesson}, "owner")
            except RuntimeFailed:
                log.exception("a lesson could not be forgotten")

    async def let_loose(self, misfit: str, on_sprite: bool) -> dict:
        """Try a program that was written to misbehave, and go back whatever it did."""
        if misfit not in {m["id"] for m in misfits.offered(on_sprite)}:
            raise RuntimeFailed(404, "There is no such program here.")
        if self.busy:
            raise RuntimeFailed(409, "Claude is building something right now. Try again later.")
        return await self._machine.rehearse({
            "name": "Shopping list", "code": misfits.MISFITS[misfit]["code"],
            "checks": misfits.CHECKS, "example": True}, "Tried a program written to misbehave")

    def _keep_failed(self, build_id: str, codes: list[str]) -> None:
        (self._failed / f"{build_id}.json").write_text(json.dumps(codes), "utf-8")

    async def rehearse(self, build_id: str, attempt: int, owner: bool) -> dict:
        """Run a try that failed once more. Everything happens now, except that Claude's code is
        the one it wrote then."""
        build = next((b for b in self.seen_by(owner) if b["id"] == build_id), None)
        codes = Machine._read(self._failed / f"{build['id']}.json", []) if build else []
        if not build or build.get("change") or not 0 <= attempt < len(codes) \
                or not codes[attempt]:
            raise RuntimeFailed(404, "That try was not kept.")
        if self.busy:
            raise RuntimeFailed(409, "Claude is building something right now. Try again later.")
        return await self._machine.rehearse({
            "name": build["name"], "code": codes[attempt], "checks": build["checks"],
            "example": True})

    async def install_shipped(self) -> None:
        """The example apps Claude wrote come with this code, with the record of their build.

        They get no special treatment here. This computer is saved, runs the same checks itself,
        and is rewound if one fails, and only then does an app and its record appear.
        """
        done = Machine._read(self._shipped, {})
        for gone in [n for n in done if not (SHIPPED / f"{n}.json").exists() and not self.busy]:
            await self._take_away(  # it no longer comes with this code
                await self._replaceable(done[gone]) or [] if done[gone].get("slug") else [])
            del done[gone]
            self._shipped.write_text(json.dumps(done), "utf-8")
        for file in sorted(SHIPPED.glob("*.json")):
            item = json.loads(file.read_text("utf-8"))
            build, failed, started = item["build"], item["failed"], time.time()
            known = done.get(file.stem)
            if self.busy or (known and known.get("build") == build["id"] and not known.get("half")):
                continue
            old = await self._replaceable(known) if known and known.get("slug") else []
            if old is None:
                known["build"] = build["id"]  # the owner changed or deleted it, so it stays so
                self._shipped.write_text(json.dumps(done), "utf-8")
                continue
            result, _ = await self._machine.try_out(
                {"name": build["name"], "code": item["code"], "checks": build["checks"],
                 "slug": None, "example": True}, lambda state, save: None)
            if result["ok"]:
                # The version before this one goes only now that the new one has passed. After an
                # update that was cut short, the new one may have got an old name that was free.
                old = [slug for slug in old if slug != result["slug"]]
                done[file.stem] = {"slug": result["slug"], "build": build["id"], "half": True,
                                   "old": old}
                self._shipped.write_text(json.dumps(done), "utf-8")
                await self._take_away(old)
                for entry in item["entries"]:
                    await self._machine.change(
                        "POST", f"/apps/{result['slug']}", {"action": "add", "value": entry})
                build |= {"slug": result["slug"], "public": True, "installed": {
                    "at": time.time(), "seconds": round(time.time() - started, 1),
                    "checks": len(build["checks"]), "passed": result["passed"]}}
                self._keep_failed(build["id"], failed)
                self._builds = [build, *self._builds][:_KEEP]
                self._keep()
                files = await self._machine.files()
                done[file.stem] = {"slug": result["slug"], "build": build["id"],
                                   "code": _digest(item["code"]),
                                   "data": files.get(f"apps/{result['slug']}.json")}
                if build["learned"]:  # so that apps written here are written knowing it too
                    await self._learn(build["request"], build["learned"])
                self._machine.note(f"Tested {build['name']}, an app Claude wrote, and kept it")
            else:
                log.error("the example app %s failed here: %s", file.stem, result["error"])
                done[file.stem] = (known or {}) | {"build": build["id"]}  # the old one stays
            self._shipped.write_text(json.dumps(done), "utf-8")

    async def _replaceable(self, known: dict) -> list[str] | None:
        """The older versions of a shipped app that a new one takes the place of, along with any
        that was cut short. None if the owner changed or deleted it, so it is theirs now."""
        code = (await self._machine.files()).get(f"apps/{known['slug']}.py")
        if not known.get("half") and (
                code is None or _digest(code) != known.get("code", _digest(code))):
            return None
        return [known["slug"], *known.get("old", [])]

    async def _take_away(self, slugs: list[str]) -> None:
        files = await self._machine.files() if slugs else {}
        for slug in slugs:
            if f"apps/{slug}.py" in files:
                await self._machine.change("DELETE", f"/apps/{slug}", None)
        self._builds = [b for b in self._builds if b["slug"] not in slugs]
        self._keep()

    async def reset_shipped(self) -> None:
        """Start those apps over with their first entries, unless the owner changed or deleted one."""
        files = await self._machine.files()
        for name, start in Machine._read(self._shipped, {}).items():
            file = SHIPPED / f"{name}.json"
            if start.get("slug") and not start.get("half") and file.exists():
                app = f"apps/{start['slug']}"
                same = files.get(f"{app}.py") == json.loads(file.read_text("utf-8"))["code"]
                if same and files.get(f"{app}.json") != start["data"]:
                    await self._machine.change(
                        "POST", "/files", {"name": f"{app}.json", "text": start["data"]})

    # Memory helps, but a build never fails because of it.

    async def _lessons(self, request: str) -> list[str]:
        try:
            found = await self._machine.ask("POST", "/lessons/search", {"about": request}, "owner")
            return found["lessons"]
        except RuntimeFailed:
            return []

    async def _learn(self, request: str, lesson: str) -> str | None:
        try:
            await self._machine.ask("POST", "/lessons", {"about": request, "lesson": lesson}, "owner")
            return lesson
        except RuntimeFailed:
            return None
