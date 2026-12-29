"""Try out a program somebody else wrote, for real, on this computer.

Nothing here cleans up after a failure. The control plane saves the whole Sprite before each try
and rewinds it after a bad one, so a half-finished change never has to be repaired by hand.
"""

from __future__ import annotations

import asyncio
import json
from typing import Literal

from pydantic import BaseModel, Field

from . import home
from .home import ProgramError

ODD_INPUTS = ("   ", "\U0001f388 \u4f60\u597d", "-1", "x" * 200)
_WHOLE_TEST_S = 60


class Check(BaseModel):
    action: Literal["add", "toggle", "remove"]
    value: str = Field(max_length=200)
    shows: str = Field("", max_length=120)


class Build(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=40_000)
    checks: list[Check] = Field(min_length=1, max_length=8)
    slug: str | None = None  # set when an existing app is changed
    example: bool = False


def _squash(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").lower().split())


def _on_screen(view: dict) -> str:
    rows = [f"[{'x' if r['done'] else ' '}] {r['text']} {r['value']}" if r["can_toggle"]
            else f"{r['text']} {r['value']}" for r in view["rows"]]
    return " | ".join(t.strip() for t in (view["headline"], view["note"], *rows) if t.strip())


def _strings(data: object) -> set[str]:
    if isinstance(data, dict):
        return set().union(*(_strings(v) for v in data.values()), set())
    if isinstance(data, list):
        return set().union(*(_strings(v) for v in data), set())
    return {data} if isinstance(data, str) else set()


class Trial:
    def __init__(self, path) -> None:
        self.path, self.data = path, path.with_suffix(".json")
        self.passed: list[str] = []
        self.missed: dict | None = None  # the planned check that was not met, and the page then

    async def show(self) -> dict:
        return home.as_view(await home.run(self.path))

    async def act(self, action: str, value: str) -> dict:
        """One action. Another process must then see the same, or the app forgot to save."""
        after = home.as_view(await home.run(self.path, action, value))
        if (again := await self.show()) != after:
            raise ProgramError(f"after {action} it showed {_on_screen(after)[:120]!r}, but opened "
                               f"again it shows {_on_screen(again)[:120]!r}")
        return after

    async def run(self, checks: list[Check], old_data: bytes | None) -> None:
        owned = _strings(json.loads(old_data)) if old_data is not None else set()

        def nothing_lost() -> None:
            kept = json.loads(self.data.read_bytes()) if self.data.exists() else None
            if lost := owned - _strings(kept):
                raise ProgramError(f"your saved data lost {sorted(lost)[0]!r}")

        view = await self.show()
        nothing_lost()
        self.passed.append("Opens")
        only_added = True
        for number, check in enumerate(checks):
            what = f"{check.action} {check.value!r}"
            no_such_row = check.action != "add" and not (
                check.value.isdigit() and int(check.value) < len(view["rows"]))
            try:
                view = await self.act(check.action, check.value)
            except ProgramError as exc:
                if no_such_row and not exc.crashed:
                    self.passed.append(f"{what} is turned down")
                    continue
                raise ProgramError(f"{what}: {exc}") from exc
            only_added &= check.action == "add"
            if only_added:
                nothing_lost()
            if check.shows and _squash(check.shows) not in _squash(_on_screen(view)):
                self.missed = {"check": number, "shown": _on_screen(view)}
                raise ProgramError(f"{what} should show {check.shows!r}, but the page shows "
                                   f"{_on_screen(view)[:300]!r}")
            self.passed.append(f"{what} shows {check.shows!r}" if check.shows else what)
        if owned:
            self.passed.append("Keeps your data")
        for odd in ODD_INPUTS:
            try:
                await self.act("add", odd)
            except ProgramError as exc:
                if exc.crashed:
                    raise ProgramError(f"crashed on the odd input {odd[:20]!r}: {exc}") from exc
        self.passed.append("Survives odd input")
        self.data.write_text('{"cut off he', "utf-8")
        try:
            await self.show()
        except ProgramError:
            self.passed.append("Never hides damaged data")
        else:
            raise ProgramError("its data file was damaged and it opened as if nothing was wrong, so "
                               "the next entry would have replaced everything")


async def build(new: Build) -> dict:
    """Install the program and use it. Reports what passed and the first thing that failed."""
    path = home._app_file(new.slug) if new.slug else home.new_file(new.name, new.example)
    trial, before = Trial(path), home.manifest()
    old_data = trial.data.read_bytes() if trial.data.exists() else None
    home.testing.add(path.stem)
    path.write_text(new.code, "utf-8", newline="\n")
    found = {"slug": path.stem, "passed": trial.passed}
    try:
        await asyncio.wait_for(trial.run(new.checks, old_data), _WHOLE_TEST_S)
        own = {f"home/apps/{path.name}", f"home/apps/{trial.data.name}"}
        after = home.manifest()
        strays = [f for f in before.keys() | after.keys()
                  if f not in own and before.get(f) != after.get(f)]
        if strays:
            # Visitors can read how a public app was built, so no name of a private file goes there.
            raise ProgramError("it changed a file that is not its own"
                               + ("" if new.example else f": {sorted(strays)[0]}"))
        trial.passed.append("Touches only its own files")
        # The tests used the real data file. The owner gets it back as it was.
        if old_data is None:
            trial.data.unlink(missing_ok=True)
        else:
            trial.data.write_bytes(old_data)
        home.testing.discard(path.stem)
        return found | {"ok": True, "app": await home.show(path)}
    except TimeoutError:
        return found | {"ok": False, "error": f"the tests took longer than {_WHOLE_TEST_S} seconds"}
    except ProgramError as exc:
        return found | {"ok": False, "error": str(exc), "missed": trial.missed}
    finally:
        home.testing.discard(path.stem)
