"""Build an app from a sentence: plan, write, try it for real, rewind if it fails, learn, repeat."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Protocol

from .machine import Machine, RuntimeFailed
from .saves import SaveError
from .writer import WriterError

log = logging.getLogger(__name__)
SHIPPED = Path(__file__).with_name("shipped")
TRIES = 3
_KEEP = 30
_BUSY = ("planning", "writing", "testing", "rewinding")


class Writer(Protocol):
    async def ready(self) -> bool: ...
    async def plan(self, request: str, given: dict) -> dict: ...
    async def write(self, request: str, given: dict, plan: dict, lessons: list[str],
                    failures: list[dict]) -> dict: ...
    async def reply(self, document: dict, wish: str) -> dict: ...


class Builder:
    def __init__(self, machine: Machine, writer: Writer) -> None:
        self._machine, self.writer = machine, writer
        self._file = machine.data / "builds.json"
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
        if owner:
            return self._builds
        public = [b for b in self._builds if b["public"]]
        taught = {b["learned"] for b in public}
        return [b | {"lessons": [x for x in b["lessons"] if x in taught]} for b in public]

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
        lesson = None
        while len(failures) < TRIES:
            self._set(build, "writing")
            await machine.stay_awake(600)
            started = time.time()
            wrote = await self.writer.write(request, given, plan, build["lessons"], failures)
            lesson = wrote.get("lesson") or lesson
            attempt = {"lines": wrote["code"].count("\n") + 1,
                       "write_s": round(time.time() - started, 1),
                       "passed": [], "error": None, "rewind": None}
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
            failures.append({"code": wrote["code"], "error": result["error"]})
        self._set(build, "failed", error=f"It still failed after {TRIES} tries. "
                                         "Nothing on the computer has changed.")

    async def install_shipped(self) -> None:
        """The example apps Claude wrote come with this code, with the record of their build.

        They get no special treatment here. This computer is saved, runs the same checks itself,
        and is rewound if one fails, and only then does an app and its record appear.
        """
        done_file = self._machine.data / "shipped.json"
        done = Machine._read(done_file, [])
        for file in sorted(SHIPPED.glob("*.json")):
            if file.stem in done or self.busy:
                continue
            item = json.loads(file.read_text("utf-8"))
            build, started = item["build"], time.time()
            result, _ = await self._machine.try_out(
                {"name": build["name"], "code": item["code"], "checks": build["checks"],
                 "slug": None, "example": True}, lambda state, save: None)
            if result["ok"]:
                for entry in item["entries"]:
                    await self._machine.change(
                        "POST", f"/apps/{result['slug']}", {"action": "add", "value": entry})
                build |= {"slug": result["slug"], "public": True, "installed": {
                    "at": time.time(), "seconds": round(time.time() - started, 1),
                    "checks": len(build["checks"])}}
                self._builds = [build, *self._builds][:_KEEP]
                self._keep()
                self._machine.note(f"Tested {build['name']}, an app Claude wrote, and kept it")
            else:
                log.error("the example app %s failed here: %s", file.stem, result["error"])
            done.append(file.stem)
            done_file.write_text(json.dumps(done), "utf-8")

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
