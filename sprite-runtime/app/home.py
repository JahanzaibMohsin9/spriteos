"""The owner's part of this computer: the review rules and the apps, as real programs on disk.

Every app is a standalone Python program with its data beside it. Each runs in its own process, so
a broken one fails by itself, with its real error.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from .config import settings

TEMPLATES = Path(__file__).parent / "templates"
KINDS = ("habits", "budget", "countdown")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TIME_LIMIT_S = 10
_views: dict[str, object] = {}


class ProgramError(RuntimeError):
    """A program on this computer failed. The message is its own last line of output."""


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


async def run(program: Path, *args: str, stdin: str = "") -> object:
    if not program.exists():
        raise ProgramError(f"{program.name} is missing")

    def go() -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(program), *args], input=stdin, encoding="utf-8",
            capture_output=True, timeout=TIME_LIMIT_S, cwd=program.parent)

    try:
        done = await asyncio.to_thread(go)
    except subprocess.TimeoutExpired as exc:
        raise ProgramError(f"{program.name} took longer than {TIME_LIMIT_S} seconds") from exc
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise ProgramError(lines[-1] if lines else f"{program.name} stopped with an error")
    try:
        return json.loads(done.stdout)
    except ValueError as exc:
        raise ProgramError(f"{program.name} printed something that is not JSON") from exc


async def view(program: Path, stdin: str = "") -> object:
    """Run a program that only reads, unless nothing it depends on has changed since last time."""
    data = program.with_suffix(".json")
    parts = [p.read_bytes() if p.exists() else b"" for p in (program, data)]
    key = hashlib.sha256(repr((program, parts, stdin, date.today())).encode()).hexdigest()
    if key not in _views:
        if len(_views) > 200:
            _views.clear()
        try:
            _views[key] = await run(program, stdin=stdin)
        except ProgramError as exc:
            _views[key] = exc
    if isinstance(_views[key], ProgramError):
        raise ProgramError(str(_views[key]))
    return _views[key]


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
    app = {"slug": path.stem, "example": path.stem.startswith("example-")}
    try:
        return app | {"ok": True, **await view(path)}
    except ProgramError as exc:
        return app | {"ok": False, "name": path.stem, "error": str(exc)}


async def list_apps() -> list[dict]:
    return list(await asyncio.gather(*(show(p) for p in sorted(apps_dir().glob("*.py")))))


def source(slug: str) -> str:
    return _app_file(slug).read_text("utf-8")


async def create(name: str, kind: str, example: bool = False, data: dict | None = None) -> dict:
    name = re.sub(r'["\\\r\n]', "", name).strip()[:40]
    slug = "-".join(re.findall(r"[a-z0-9]+", name.lower())) or kind
    slug = f"example-{slug}" if example else slug.removeprefix("example-") or kind
    path, n = apps_dir() / f"{slug}.py", 2
    while path.exists() and not example:
        path, n = apps_dir() / f"{slug}-{n}.py", n + 1
    apps_dir().mkdir(parents=True, exist_ok=True)
    code = (TEMPLATES / f"{kind}.py").read_text("utf-8")
    path.write_text(code.replace("__NAME__", name or kind.title()), "utf-8")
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


async def create_examples() -> None:
    today = date.today()

    def back(*days: int) -> list[str]:
        return [(today - timedelta(days=d)).isoformat() for d in days]

    await create("Daily habits", "habits", True, {"habits": [
        {"name": "Read 20 minutes", "days": back(*range(6))},
        {"name": "Walk before lunch", "days": back(0, 1, 2)},
        {"name": "Inbox to zero", "days": back(1, 2)},
    ]})
    await create("Holiday budget", "budget", True, {"limit": 500, "items": [
        {"text": "Alpaca throw", "price": 148}, {"text": "Espresso grinder", "price": 215},
        {"text": "Cedar gift box", "price": 32},
    ]})
    await create("Coming up", "countdown", True, {"items": [
        {"text": "Lease notice deadline", "due": "2027-01-10"},
        {"text": "Return window closes", "due": "2027-01-24"},
        {"text": "Passport expires", "due": "2027-03-01"},
    ]})
