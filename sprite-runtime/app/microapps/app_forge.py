"""Micro-App #3: App Forge (Self-Growing Personal Micro-App Builder + Universal Harness).

Synthesizes domain-aware, executable Python micro-apps directly onto the Sprite's
persistent disk (`app/microapps/generated/<slug>.py`), auto-checkpoints BEFORE
writing via Control Plane, dynamically imports & smoke-tests the module, indexes
its capability in Pinecone, and records a WorkOS Audit Log event!
"""

from __future__ import annotations

import importlib.util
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
        "archetype": "tracker",
        "icon": "flame",
        "description": "Personal daily focus & coding streak tracker running natively on your Sprite.",
        "default_items": [
            {"label": "Deep Work (90 min)", "value": 12, "unit": "days", "status": "done"},
            {"label": "Ship 1 Sprite Experiment", "value": 4, "unit": "days", "status": "done"},
            {"label": "Inbox Zero Before 6 PM", "value": 7, "unit": "days", "status": "pending"},
        ],
    },
    "holiday-budget-guard": {
        "name": "Holiday Budget Guard",
        "archetype": "ledger",
        "icon": "wallet",
        "description": "Tracks holiday gift spend against your $500 cap with live running totals & over-cap alerts.",
        "default_items": [
            {"label": "Alpaca Throw (Nordic Craft)", "value": 148.0, "unit": "USD", "status": "verified"},
            {"label": "Espresso Grinder Pro", "value": 215.0, "unit": "USD", "status": "over-100"},
            {"label": "Cedar Gift Box", "value": 32.0, "unit": "USD", "status": "verified"},
        ],
    },
    "price-drop-watcher": {
        "name": "Price Drop Watcher",
        "archetype": "radar",
        "icon": "trending-down",
        "description": "Watches target wishlist items and highlights deals ready to buy.",
        "default_items": [
            {"label": "Apple AirPods Pro 3", "value": 219.0, "unit": "USD", "status": "watching"},
            {"label": "M5Stack StopWatch Kit", "value": 49.0, "unit": "USD", "status": "buy-now"},
            {"label": "Mechanical Split Keyboard", "value": 189.0, "unit": "USD", "status": "watching"},
        ],
    },
}


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    return slug[:36] or "personal-tool"


def _detect_archetype(prompt: str) -> str:
    low = prompt.lower()
    if any(w in low for w in ("budget", "expense", "bill", "split", "spend", "cost", "money", "tax")):
        return "ledger"
    if any(w in low for w in ("price", "watch", "renew", "subscription", "radar", "deadline", "alert")):
        return "radar"
    return "tracker"


def _render_microapp_source(
    slug: str,
    name: str,
    description: str,
    prompt: str,
    archetype: str,
    items: list[dict[str, Any]],
) -> str:
    items_py = repr(items)
    return f'''"""Auto-forged SpriteOS Micro-App: {name} (archetype={archetype})"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

APP_META = {{
    "slug": {slug!r},
    "name": {name!r},
    "archetype": {archetype!r},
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


def _compute_metrics(items: list) -> dict:
    nums = [float(i.get("value", 0) or 0) for i in items if isinstance(i.get("value"), (int, float))]
    total = round(sum(nums), 2)
    if APP_META["archetype"] == "ledger":
        cap = 500.0
        return {{
            "summary_label": f"Total Spend: ${{total:,.2f}} / ${{cap:,.0f}} cap",
            "total_value": total,
            "over_cap": total > cap,
            "remaining_usd": round(cap - total, 2),
        }}
    if APP_META["archetype"] == "radar":
        alerts = sum(1 for i in items if str(i.get("status", "")).lower() in ("buy-now", "alert", "urgent"))
        return {{
            "summary_label": f"Tracking {{len(items)}} targets · {{alerts}} actionable alerts",
            "total_value": total,
            "alerts": alerts,
        }}
    done = sum(1 for i in items if str(i.get("status", "")).lower() in ("done", "completed", "added-live"))
    return {{
        "summary_label": f"{{done}}/{{len(items)}} active · Combined streak: {{int(total)}}",
        "total_value": total,
        "completed": done,
    }}


STATE_ITEMS = _load_items()


def run_action(payload: dict | None = None) -> dict:
    payload = payload or {{}}
    items = _load_items()
    new_label = str(payload.get("add_item", "")).strip()
    if new_label:
        amt_match = re.search(r"\\$([0-9,]+(?:\\.[0-9]{{1,2}})?)|\\b([0-9,]+(?:\\.[0-9]{{1,2}})?)\\s*USD\\b", new_label, re.IGNORECASE)
        if amt_match and APP_META["archetype"] in ("ledger", "radar"):
            raw_num = (amt_match.group(1) or amt_match.group(2) or "0").replace(",", "")
            val = float(raw_num)
            unit = "USD"
        else:
            val = 1
            unit = "streak"
        status = "over-100" if (unit == "USD" and val > 100) else "added-live"
        items.append({{"label": new_label, "value": val, "unit": unit, "status": status}})
        _STATE_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return {{
        "meta": APP_META,
        "items": items,
        "metrics": _compute_metrics(items),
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
            snapshot = mod.run_action()
            apps.append(
                {
                    **mod.APP_META,
                    "file_path": f"app/microapps/generated/{py_file.name}",
                    "status": "healthy",
                    "items": snapshot["items"],
                    "metrics": snapshot.get("metrics", {}),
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
        archetype = bp["archetype"]
        description = bp["description"]
        items = bp["default_items"]
    else:
        clean_title = prompt.strip().rstrip(".")
        short_name = " ".join(clean_title.split()[:4]).title() or "Custom Personal Tool"
        slug = _slugify(short_name)
        name = short_name
        archetype = _detect_archetype(clean_title)
        description = f"Bespoke personal {archetype} forged on Sprite: {clean_title}"
        if archetype == "ledger":
            items = [
                {"label": "CloudPeak Q4 Renewal", "value": 124.5, "unit": "USD", "status": "over-100"},
                {"label": "Flight Delay Meal Reimbursement", "value": 186.4, "unit": "USD", "status": "verified"},
            ]
        elif archetype == "radar":
            items = [
                {"label": "CloudPeak Storage Auto-Renew (Jan 15)", "value": 124.5, "unit": "USD", "status": "urgent"},
                {"label": "Apartment Lease Cap Notice (Jan 10)", "value": 2320.0, "unit": "USD", "status": "alert"},
            ]
        else:
            items = [
                {"label": f"Primary workflow for {short_name}", "value": 1, "unit": "days", "status": "done"},
                {"label": "Synced with Pinecone personal memory", "value": 1, "unit": "days", "status": "done"},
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
    source = _render_microapp_source(slug, name, description, prompt, archetype, items)
    target_file.write_text(source, encoding="utf-8")

    # 3. Dynamically import and execute self-healthcheck
    mod = _load_generated_module(target_file)
    smoke = mod.run_action()

    # 4. Index new micro-app into shared Pinecone memory + WorkOS audit log
    memory = await pinecone_adapter.upsert(
        record_id=f"mem_forge_{slug}",
        text=f"Forged personal {archetype} micro-app '{name}' ({slug}): {description}",
        source_app="app-forge",
        metadata={"slug": slug, "archetype": archetype, "file": target_file.name},
    )
    audit = await workos_adapter.record_audit_event(
        action="spriteos.app_forge.deployed",
        actor="agent@spriteos",
        target=f"microapp:{slug}",
        metadata={
            "name": name,
            "archetype": archetype,
            "checkpoint": checkpoint_info.get("checkpoint", {}).get("id"),
        },
    )

    return {
        "status": "deployed",
        "slug": slug,
        "name": name,
        "archetype": archetype,
        "file_path": f"app/microapps/generated/{target_file.name}",
        "mount_endpoint": f"/api/apps/generated/{slug}/run",
        "pre_mutation_checkpoint": checkpoint_info,
        "smoke_check": smoke,
        "pinecone_memory": memory,
        "workos_audit": audit,
    }


VALID_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def execute_forged_app(slug: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    if not VALID_SLUG_RE.fullmatch(slug):
        raise ValueError(f"Invalid micro-app slug: '{slug}'")
    base_dir = settings.generated_apps_dir.resolve()
    target_file = (base_dir / f"{slug}.py").resolve()
    if not target_file.is_relative_to(base_dir):
        raise ValueError("Path traversal blocked")
    if not target_file.exists():
        raise FileNotFoundError(f"Forged micro-app '{slug}' not found on Sprite disk")
    mod = _load_generated_module(target_file)
    return mod.run_action(payload or {})
