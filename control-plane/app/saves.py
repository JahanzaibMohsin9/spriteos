"""Save points: whole-machine Sprite checkpoints, or copies of the home folder in local mode."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from datetime import UTC, datetime
from typing import Protocol

import httpx

from .config import Settings

# A connection that was open when a Sprite went to sleep is dead when it wakes, and the first request
# on it hangs until it times out. So none is ever kept for later.
FRESH = httpx.Limits(max_keepalive_connections=0)
log = logging.getLogger(__name__)
PREFIX = "save-"  # save points made by this version; older ones hold older code


class SaveError(RuntimeError):
    pass


class Asleep(SaveError):
    """A Sprite can only be restored while it is running."""


def new_id() -> str:
    return PREFIX + datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")[:-3]


class Saves(Protocol):
    async def create(self, comment: str) -> str: ...
    async def list(self) -> list[dict]: ...
    async def restore(self, save_id: str) -> None: ...
    async def stay_awake(self, seconds: float) -> None: ...


class SpriteSaves:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(
            base_url=f"{settings.sprites_api}/v1/sprites/{settings.sprite_name}", timeout=90,
            limits=FRESH, transport=transport, headers={
                "Authorization": f"Bearer {settings.sprites_token.get_secret_value()}",
                "Sprites-Api-Version": settings.sprites_api_version})

    async def _call(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        try:
            reply = await self._http.request(method, path, json=body)
        except httpx.HTTPError as exc:
            log.warning("the Sprites API did not answer: %r", exc)
            raise SaveError("The Sprites API did not answer.") from exc
        if reply.is_error:
            log.warning("the Sprites API answered %s: %s", reply.status_code, reply.text[:300])
            raise SaveError(f"The Sprites API answered {reply.status_code}.")
        return reply

    async def _stream(self, path: str, body: dict) -> list[dict]:
        """These answer 200 before they finish. A later `error` line means it failed."""
        reply = await self._call("POST", path, body)
        events = [json.loads(line) for line in reply.text.splitlines() if line.strip()]
        for event in events:
            if event.get("type") == "error" and "sprite_not_running" in json.dumps(event):
                raise Asleep("the Sprite is asleep")
            if event.get("type") == "error":
                log.warning("the Sprites API reported: %s", event)
                raise SaveError("The Sprites API reported an error.")
        return events

    async def create(self, comment: str) -> str:
        save_id = new_id()
        await self._stream("/checkpoint", {"id": save_id, "comment": comment})
        return save_id

    async def list(self) -> list[dict]:
        found = (await self._call("GET", "/checkpoints")).json()
        found = found if isinstance(found, list) else found.get("checkpoints", [])
        return sorted(
            ({"id": c["id"], "comment": c.get("comment") or "", "at": c.get("created_at")
              or c.get("create_time")} for c in found if str(c["id"]).startswith(PREFIX)),
            key=lambda c: c["id"], reverse=True)

    async def restore(self, save_id: str) -> None:
        events = await self._stream("/restore", {"id": save_id})
        if not any(e.get("type") == "restore" for e in events):
            raise SaveError("the restore ended without confirming that it finished")

    async def stay_awake(self, seconds: float) -> None:
        """Hold the Sprite this runs on awake, or let it go with 0. It sleeps when no request is
        open, and its timers then stand still, so a promised rewind would not happen.
        A Sprite may do this for itself. The API token here is not allowed to, which is right."""
        how = ("--for", f"{round(seconds)}s") if seconds else ("--release",)
        try:
            asked = await asyncio.create_subprocess_exec(
                "/.sprite/bin/sprite-env", "keep-awake", *how,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, problem = await asyncio.wait_for(asked.communicate(), 15)
        except (OSError, TimeoutError) as exc:
            raise SaveError(f"could not ask to stay awake: {exc!r}") from exc
        if asked.returncode != 0:
            raise SaveError(f"could not stay awake: {problem.decode(errors='replace')[:200]}")


class LocalSaves:
    def __init__(self, settings: Settings) -> None:
        self._home, self._folder = settings.local_home, settings.data / "saves"

    async def create(self, comment: str) -> str:
        save_id = new_id()
        shutil.copytree(self._home, self._folder / save_id / "home",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self._folder / save_id / "save.json").write_text(json.dumps(
            {"id": save_id, "comment": comment, "at": datetime.now(UTC).isoformat()}), "utf-8")
        return save_id

    async def list(self) -> list[dict]:
        found = [json.loads(p.read_text("utf-8")) for p in self._folder.glob("*/save.json")]
        return sorted(found, key=lambda c: c["id"], reverse=True)

    async def restore(self, save_id: str) -> None:
        saved = self._folder / save_id / "home"
        if not saved.is_dir():
            raise SaveError(f"there is no save point {save_id}")
        for attempt in range(5):  # Windows can briefly hold a file that a program just used
            try:
                shutil.rmtree(self._home, ignore_errors=False)
                break
            except FileNotFoundError:
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(0.1)
        shutil.copytree(saved, self._home)

    async def stay_awake(self, seconds: float) -> None:
        pass


def make_saves(settings: Settings) -> Saves:
    if not settings.is_sprite:
        return LocalSaves(settings)
    if not settings.sprites_token.get_secret_value():
        raise RuntimeError("SPRITES_CONTROL_TOKEN is required when SPRITEOS_MODE=sprite")
    return SpriteSaves(settings)
