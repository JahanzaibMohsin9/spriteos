"""Micro-App #3: App Forge (Self-Growing Personal Micro-App Builder + Universal Harness).

Writes REAL Python micro-app modules directly onto the Sprite's persistent disk
(`app/microapps/generated/<slug>.py`), auto-checkpoints via Control Plane BEFORE
writing, dynamically imports and verifies the new app, indexes its capability in
Pinecone, and records an immutable WorkOS Audit Log event!
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.config import settings
from app.connectors.partners import pinecone_adapter, workos_adapter

BLUEPRINTS: dict[str, dict[str, Any]] = {
    "habit-streak-board": {
        "name": "Habit Streak Board",
        "icon": "flame",
        "description": "Personal daily focus & coding streak tracker running natively on your Sprite.",
        "default_items": [
            {"label": "Deep Work (90 min)", "streak": 12, "done_today": True},
            {"label": "Ship 1 Sprite Experiment", "streak": 4, "done_today": True},
            {"label": "Inbox Zero Before 6 PM", "streak": 7, "done_today": False},
        ],
    },
    "holiday-budget-guard": {
        "name": "Holiday Budget Guard",
        "icon": "wallet",
        "description": "Tracks holiday gift spend against your $500 cap using real Box receipt totals.",
        "default_items": [
            {"label": "Alpaca Throw (Nordic Craft)", "amount": 148.0, "status": "verified"},
            {"label": "Espresso Grinder Pro", "amount": 215.0, "status": "over-100"},
            {"label": "Cedar Gift Box", "amount": 32.0, "status": "verified"},
        ],
    },
    "price-drop-watcher": {
        "name": "Price Drop Watcher",
        "icon": "trending-down",
        "description": "Watches target wishlist items and alerts when discounts cross 20%.",
        "default_items": [
            {"label": "Apple AirPods Pro 3", "current_usd": 219.0, "target_usd": 199.0},
            {"label": "M5Stack StopWatch Kit", "current_usd": 49.0, "target_usd": 55.0},
            {"label": "Mechanical Split Keyboard", "current_usd": 189.0, "target_usd": 175.0},
        ],
    },
}


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    return slug[:36] or "personal-tool"


def _render_microapp_source(slug: str, name: str, description: str, prompt: str, items: list[dict[str, Any]]) -> str:
    items_py = repr(items)
    return f'''"""Auto-forged SpriteOS Micro-App: {name}"""
import json
from datetime import datetime, timezone
from pathlib import Path

APP_META = {{
    "slug": {slug!r},
    "name": {name!r},
    "description": {description!r},
    "prompt": {prompt!r},
    "created_at": {datetime.now(timezone.utc).isoformat()!r},
    "forged_on_sprite": True,
}}

_STATE_FILE = Path(__file__).with_suffix(".state.json")
_DEFAULT_ITEMS = {items_py}


def _load_items() -> list:
    if _STATE_FILE.exists():
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    return list(_DEFAULT_ITEMS)


STATE_ITEMS = _load_items()


def run_action(payload: dict | None = None) -> dict:
    payload = payload or {{}}
    items = _load_items()
    new_label = str(payload.get("add_item", "")).strip()
    if new_label:
        items.append({{"label": new_label, "status": "added-live", "streak": 1}})
        _STATE_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return {{
        "meta": APP_META,
        "items": items,
        "count": len(items),
        "executed_at": datetime.now(timezone.utc).isoformat(),
    }}
'''


def _load_generated_module(py_file: Path) -> Any:
    spec = importlib.util.spec_from_file_location(f"spriteos_gen_{py_file.stem}", py_file)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load generated micro-app: {py_file.name}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def list_forged_apps() -> list[dict[str, Any]]:
    apps: list[dict[str, Any]] = []
    if not settings.generated_apps_dir.exists():
        return apps
    for py_file in sorted(settings.generated_apps_dir.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        try:
            mod = _load_generated_module(py_file)
            apps.append(
                {
                    **mod.APP_META,
                    "file_path": f"app/microapps/generated/{py_file.name}",
                    "status": "healthy",
                    "items": mod.STATE_ITEMS,
                    "source_code": py_file.read_text(encoding="utf-8"),
                }
            )
        except Exception as exc:
            apps.append(
                {
                    "slug": py_file.stem,
                    "name": py_file.stem,
                    "status": "crashed",
                    "error": str(exc),
                }
            )
    return apps


async def forge_new_microapp(prompt: str, blueprint_slug: str | None = None) -> dict[str, Any]:
    """Checkpoint Sprite -> generate real Python micro-app -> mount & verify -> index in Pinecone."""
    bp = BLUEPRINTS.get(blueprint_slug or "")
    if bp:
        slug = blueprint_slug or _slugify(bp["name"])
        name = bp["name"]
        description = bp["description"]
        items = bp["default_items"]
    else:
        clean_title = prompt.strip().rstrip(".")
        short_name = " ".join(clean_title.split()[:4]).title() or "Custom Personal Tool"
        slug = _slugify(short_name)
        name = short_name
        description = f"Bespoke personal micro-app forged on Sprite: {clean_title}"
        items = [
            {"label": f"Primary task for {short_name}", "status": "active", "streak": 1},
            {"label": "Connected to Pinecone personal memory", "status": "ready", "streak": 1},
        ]

    # 1. Request pre-mutation safety checkpoint from Control Plane (outside Sprite)
    checkpoint_info: dict[str, Any] = {"skipped": True}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{settings.control_plane_url}/api/checkpoints",
                json={"comment": f"Pre-forge safety snapshot before installing '{name}'"},
            )
            if resp.status_code == 200:
                checkpoint_info = resp.json()
    except Exception as exc:
        checkpoint_info = {"warning": f"Control plane unreachable: {exc}"}

    # 2. Write REAL executable Python module onto Sprite persistent disk
    settings.generated_apps_dir.mkdir(parents=True, exist_ok=True)
    target_file = settings.generated_apps_dir / f"{slug}.py"
    source = _render_microapp_source(slug, name, description, prompt, items)
    target_file.write_text(source, encoding="utf-8")

    # 3. Dynamically import and execute self-healthcheck
    mod = _load_generated_module(target_file)
    smoke = mod.run_action()

    # 4. Index new micro-app into shared Pinecone memory + WorkOS audit log
    memory = await pinecone_adapter.upsert(
        record_id=f"mem_forge_{slug}",
        text=f"Forged personal micro-app '{name}' ({slug}): {description}",
        source_app="app-forge",
        metadata={"slug": slug, "file": target_file.name},
    )
    audit = await workos_adapter.record_audit_event(
        action="spriteos.app_forge.deployed",
        actor="agent@spriteos",
        target=f"microapp:{slug}",
        metadata={"name": name, "checkpoint": checkpoint_info.get("checkpoint", {}).get("id")},
    )

    return {
        "status": "deployed",
        "slug": slug,
        "name": name,
        "file_path": f"app/microapps/generated/{target_file.name}",
        "mount_endpoint": f"/api/apps/generated/{slug}/run",
        "pre_mutation_checkpoint": checkpoint_info,
        "smoke_check": smoke,
        "pinecone_memory": memory,
        "workos_audit": audit,
    }


def execute_forged_app(slug: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    target_file = settings.generated_apps_dir / f"{slug}.py"
    if not target_file.exists():
        raise FileNotFoundError(f"Forged micro-app '{slug}' not found on Sprite disk")
    mod = _load_generated_module(target_file)
    return mod.run_action(payload or {})
