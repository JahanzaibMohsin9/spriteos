"""The owner's part of this computer: the review rules and the apps, as real programs on disk.

Every app is a standalone Python program with its data beside it. Each runs in its own process, so
a broken one fails by itself, with its real error.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import settings

TEMPLATES = Path(__file__).parent / "templates"
PDF_READER = Path(__file__).with_name("read_pdf.py")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TIME_LIMIT_S = 10
BIGGEST_DATA = 2_000_000
# An app runs in a room of its own: an empty folder with a copy of the program and its data. Nobody may
# have read its code yet, so on a Sprite that room is also locked. There is no network, so no Box, no
# Pinecone and no internet. It cannot see the home folder, other programs or the machine's sockets.
# The rest of the disk is read-only, so it cannot change this runtime, which does have a network.
# Shared memory and the like are empty and its own, so it cannot leave anything there for its next
# run or for another app. And it has no privileges to undo any of that.
LOCKED = (
    "unshare", "--map-root-user", "--net", "--mount", "--ipc", "--pid", "--fork", "--kill-child", "sh", "-c",
    'mount --bind "$1" /mnt && for hidden in "$2" /tmp /.sprite /.fly /run /dev/shm '
    '/dev/mqueue /proc; do '
    'mount -t tmpfs none "$hidden" || exit 1; done && mount -o remount,bind,ro / && cd /mnt && shift 2 '
    '&& exec setpriv --bounding-set=-all --inh-caps=-all --no-new-privs "$@"', "app")
_views: dict[str, object] = {}
testing: set[str] = set()  # apps being tried out right now, with made-up entries in them


class ProgramError(RuntimeError):
    """A program on this computer failed. The message is its own last line of output.
    `crashed` tells a bug apart from an app politely turning down what was typed. `passing` means
    that trying again may well work."""

    def __init__(self, message: str, crashed: bool = True, passing: bool = False) -> None:
        super().__init__(message)
        self.crashed, self.passing = crashed, passing


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=300)
    value: str = Field("", max_length=80)
    done: bool = False
    can_toggle: bool = False
    alert: bool = False


class View(BaseModel):
    """What an app may put on the page. Anything else is a bug in the app."""
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=60)
    kind: str = Field("", max_length=20)
    headline: str = Field(min_length=1, max_length=120)
    note: str = Field("", max_length=200)
    add_hint: str = Field("", max_length=80)
    progress: float | None = Field(None, ge=0, le=1)
    alert: bool = False
    rows: list[Row] = Field(max_length=300)


def as_view(output: object) -> dict:
    try:
        return View.model_validate(output).model_dump()
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "the output"
        raise ProgramError(f"{where}: {first['msg']}") from exc


def rules_file() -> Path:
    return settings.home / "rules.py"


def apps_dir() -> Path:
    return settings.home / "apps"


def prepare() -> None:
    """Set up a home folder on the very first start. Damage is never papered over here."""
    if not settings.home.exists():
        apps_dir().mkdir(parents=True)
        rules_file().write_text((TEMPLATES / "rules.py").read_text("utf-8"), "utf-8")


def manifest() -> dict[str, str]:
    """A hash of every file in the home folder and of this program itself.

    The program counts because a rewind brings its code back too. After an update, a save point
    from before it must not pass as one of the computer as it is now.
    """
    return {
        f"{name}/{p.relative_to(folder).as_posix()}": hashlib.sha256(p.read_bytes()).hexdigest()
        for name, folder in (("home", settings.home), ("app", Path(__file__).parent))
        for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
    }


def contents() -> dict[str, str | None]:
    """Every file in the home folder as text, or None for one that is not text."""
    found: dict[str, str | None] = {}
    for path in sorted(settings.home.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8") if len(raw) <= 200_000 else None
            except UnicodeDecodeError:
                text = None
            found[path.relative_to(settings.home).as_posix()] = text
    return found


def put_back(name: str, text: str | None) -> None:
    """Make one file what it was in a save point. None means it was not there."""
    path = (settings.home / name).resolve()
    if path.parent not in (settings.home.resolve(), apps_dir().resolve()):
        raise KeyError(name)
    if text is None:
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


def _keep_data(new: Path, kept: Path) -> None:
    """Take over the data an app saved. Only its own plain file: a link could point anywhere."""
    if new.is_symlink() or not new.is_file():
        return
    if new.stat().st_size > BIGGEST_DATA:
        raise ProgramError("it tried to save more than 2 MB")
    saved = new.read_bytes()
    if not kept.exists() or kept.read_bytes() != saved:
        half = kept.with_suffix(".half")
        half.write_bytes(saved)
        half.replace(kept)  # so a sudden stop leaves the old data or the new, never a mix


async def run(program: Path, *args: str, stdin: str = "") -> object:
    if not program.exists():
        raise ProgramError(f"{program.name} is missing")

    def go(start: Path | str, folder: Path, *lock: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*lock, sys.executable, "-X", "utf8", str(start), *args], input=stdin, encoding="utf-8",
            capture_output=True, timeout=TIME_LIMIT_S, cwd=folder)

    def in_a_room() -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory(prefix="room-", ignore_cleanup_errors=True) as name:
            room, data = Path(name), program.with_suffix(".json")
            start, is_app = program, program.parent == apps_dir()
            lock = (*LOCKED, name, str(settings.home)) if settings.is_sprite and LOCKED else ()
            if is_app:
                shutil.copyfile(program, room / program.name)
                if data.exists():
                    shutil.copyfile(data, room / data.name)
                start = f"/mnt/{program.name}" if lock else room / program.name
            done = go(start, room, *lock)
            if is_app and args and done.returncode == 0:
                _keep_data(room / data.name, data)
            return done

    try:
        if program.parent == apps_dir() or program == PDF_READER:
            done = await asyncio.to_thread(in_a_room)
        else:
            done = await asyncio.to_thread(go, program, program.parent)
    except subprocess.TimeoutExpired as exc:
        raise ProgramError(f"{program.name} took longer than {TIME_LIMIT_S} seconds",
                           passing=True) from exc
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise ProgramError(lines[-1][:300] if lines else f"{program.name} stopped with an error",
                           crashed=not lines or "Traceback" in done.stderr
                           or "SyntaxError" in lines[-1])
    try:
        return json.loads(done.stdout)
    except ValueError as exc:
        raise ProgramError(f"{program.name} printed something that is not JSON") from exc


async def view(program: Path, stdin: str = "") -> object:
    """Run a program that only reads, unless nothing it depends on has changed since last time."""
    def now() -> str:
        parts = [p.read_bytes() if p.exists() else b""
                 for p in (program, program.with_suffix(".json"))]
        return hashlib.sha256(repr((program, parts, stdin, date.today())).encode()).hexdigest()

    if (key := now()) in _views:
        shown = _views[key]
    else:
        try:
            shown = await run(program, stdin=stdin)
        except ProgramError as exc:
            if exc.passing:
                raise
            shown = exc
        if now() == key:  # otherwise it changed while it ran, and this belongs to neither version
            if len(_views) > 200:
                _views.clear()
            _views[key] = shown
    if isinstance(shown, ProgramError):
        raise ProgramError(str(shown), shown.crashed)
    return shown


async def review(documents: list[dict]) -> list[dict]:
    return await view(rules_file(), json.dumps(documents))


def _app_file(slug: str) -> Path:
    if not SLUG.fullmatch(slug):
        raise KeyError(slug)
    path = apps_dir() / f"{slug}.py"
    if not path.exists():
        raise KeyError(slug)
    return path


async def show(path: Path) -> dict:
    app = {"slug": path.stem, "example": path.stem.startswith("example-"),
           "testing": path.stem in testing}
    if app["testing"]:
        return app | {"ok": True, "name": path.stem, "headline": "", "rows": []}
    try:
        return app | {"ok": True, **as_view(await view(path))}
    except ProgramError as exc:
        return app | {"ok": False, "name": path.stem, "error": str(exc)}


async def list_apps() -> list[dict]:
    return list(await asyncio.gather(*(show(p) for p in sorted(apps_dir().glob("*.py")))))


def source(slug: str) -> str:
    return _app_file(slug).read_text("utf-8")


def new_file(name: str, example: bool, replace: bool = False) -> Path:
    """Where a new app goes. Only names starting with "example-" are ever shown to visitors."""
    slug = "-".join(re.findall(r"[a-z0-9]+", name.lower()))
    slug = f"example-{slug or 'app'}" if example else slug.removeprefix("example-") or "app"
    path, n = apps_dir() / f"{slug}.py", 2
    while path.exists() and not replace:
        path, n = apps_dir() / f"{slug}-{n}.py", n + 1
    apps_dir().mkdir(parents=True, exist_ok=True)
    return path


def _from_template(name: str, kind: str) -> str:
    return (TEMPLATES / f"{kind}.py").read_text("utf-8").replace("__NAME__", name)


async def create(name: str, kind: str, example: bool = False, data: dict | None = None) -> dict:
    name = re.sub(r'["\\\r\n]', "", name).strip()[:40]
    path = new_file(name or kind, example, replace=example)
    path.write_text(_from_template(name or kind.title(), kind), "utf-8")
    if data is not None:
        path.with_suffix(".json").write_text(json.dumps(data), "utf-8")
    return await show(path)


async def act(slug: str, action: str, value: str) -> dict:
    path = _app_file(slug)
    await run(path, action, value)
    return await show(path)


def delete(slug: str) -> None:
    path = _app_file(slug)
    path.with_suffix(".json").unlink(missing_ok=True)
    path.unlink()


async def create_examples(again: bool = False) -> None:
    """The example apps made from templates. `again` starts them over, but leaves alone any that
    the owner changed or deleted."""
    async def put(name: str, kind: str, data: dict) -> None:
        path = apps_dir() / f"example-{name.lower().replace(' ', '-')}.py"
        if not again or (path.exists() and path.read_text("utf-8") == _from_template(name, kind)):
            await create(name, kind, True, data)

    today = date.today()

    def back(*days: int) -> list[str]:
        return [(today - timedelta(days=d)).isoformat() for d in days]

    await put("Daily habits", "habits", {"habits": [
        {"name": "Read 20 minutes", "days": back(*range(6))},
        {"name": "Walk before lunch", "days": back(0, 1, 2)},
        {"name": "Inbox to zero", "days": back(1, 2)},
    ]})
    await put("Holiday budget", "budget", {"limit": 500, "items": [
        {"text": "Alpaca throw", "price": 148}, {"text": "Espresso grinder", "price": 215},
        {"text": "Cedar gift box", "price": 32},
    ]})
    await put("Coming up", "countdown", {"items": [
        {"text": "Lease notice deadline", "due": "2027-01-22"},
        {"text": "Return window closes", "due": "2027-02-07"},
        {"text": "Passport expires", "due": "2027-03-01"},
    ]})
