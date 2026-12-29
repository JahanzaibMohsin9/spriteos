"""What this computer does by itself once a day, and after an update.

It sleeps when nobody is there. A cron job on the control Sprite wakes it (see scripts/deploy.sh),
and this notices that a new day has begun. It makes a save point, puts the examples in order and
reads every document again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from .builder import Builder
from .machine import Machine, RuntimeFailed
from .saves import SaveError

log = logging.getLogger(__name__)
_LOOK_S = 15
_TRY_AGAIN_S = 120
_SOON_DAYS = 14


def _version() -> str:
    """Changes with every update of this program."""
    files = sorted(p for p in Path(__file__).parent.rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts)
    return hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()[:16]


class Daily:
    def __init__(self, machine: Machine, builder: Builder) -> None:
        self._machine, self._builder = machine, builder
        self._file = machine.data / "daily.json"
        self._version = _version()
        self.last: dict = Machine._read(self._file, {})
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def aclose(self) -> None:
        if self._task:
            self._task.cancel()

    def due(self) -> bool:
        return (self.last.get("day"), self.last.get("version")) != (self._today(), self._version)

    def again(self) -> None:
        self.last = self.last | {"day": None}

    @staticmethod
    def _today() -> str:
        return datetime.now(UTC).date().isoformat()

    async def _loop(self) -> None:
        while True:
            wait = _LOOK_S
            if self.due() and not self._builder.busy:
                try:
                    await self._machine.stay_awake(300)
                    await self.run()
                except (RuntimeFailed, SaveError) as exc:
                    log.warning("the daily check has to wait: %s", exc)
                    wait = _TRY_AGAIN_S
                except Exception:
                    log.exception("the daily check failed")
                    wait = _TRY_AGAIN_S
                finally:
                    await self._machine.stay_awake(0)
            await asyncio.sleep(wait)

    async def run(self) -> None:
        await self._look("owner")  # nothing is saved or changed until everything can be reached
        kept = await self._machine.change("POST", "/examples/refresh", None,
                                          save_as="Daily save point", reuse=True)
        if kept.get("examples"):
            await self._builder.install_shipped()
            await self._builder.reset_shipped()
        found = {role: self._summary(await self._look(role)) for role in ("owner", "visitor")}
        self.last = {"day": self._today(), "version": self._version, "at": time.time(), **found}
        self._file.write_text(json.dumps(self.last), "utf-8")
        self._machine.note("Read every document again, as it does each day")

    async def _look(self, role: str) -> dict:
        state = await self._machine.ask("GET", "/state", role=role)
        if problem := state["documents_error"] or state["review_error"]:
            raise RuntimeFailed(503, problem)
        if state["documents_loading"]:
            raise RuntimeFailed(503, "the documents are still loading")
        return state

    def _summary(self, state: dict) -> dict:
        today = datetime.now(UTC).date()
        days = [(datetime.fromisoformat(f["due"]).date() - today).days
                for f in state["findings"] if f["due"]]
        return {"documents": len(state["documents"]),
                "soon": sum(0 <= d <= _SOON_DAYS for d in days)}

    def seen_by(self, role: str) -> dict | None:
        return {"at": self.last["at"], **self.last[role]} if "at" in self.last else None
