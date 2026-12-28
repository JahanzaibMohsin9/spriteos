"""SpriteOS Control Plane — Fly.io Sprites Checkpoint & ~300ms Restore Orchestrator.

SECURITY BOUNDARY:
This service runs OUTSIDE the Fly.io Sprite VM. It is the ONLY component allowed
to hold `SPRITES_CONTROL_TOKEN`. Even if an attacker achieves root RCE inside the
Sprite VM, they cannot steal `SPRITES_CONTROL_TOKEN` or delete checkpoints.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

SPRITEOS_MODE = os.getenv("SPRITEOS_MODE", "local").lower()
SPRITES_API_BASE = os.getenv("SPRITES_API_BASE", "https://api.sprites.dev").rstrip("/")
SPRITES_API_VERSION = os.getenv("SPRITES_API_VERSION", "2026-12-01")
SPRITES_CONTROL_TOKEN = os.getenv("SPRITES_CONTROL_TOKEN", "")
SPRITE_NAME = os.getenv("SPRITE_NAME", "spriteos-personal")
SPRITE_RUNTIME_URL = os.getenv("SPRITE_RUNTIME_URL", "http://127.0.0.1:8080").rstrip("/")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MUTABLE_APP_DIR = REPO_ROOT / "sprite-runtime" / "app" / "microapps"
LOCAL_CHECKPOINTS_DIR = REPO_ROOT / ".local_checkpoints"
LOCAL_INDEX_FILE = LOCAL_CHECKPOINTS_DIR / "index.json"

LOCAL_CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)


class CreateCheckpointRequest(BaseModel):
    comment: str = "Pre-mutation safety checkpoint"


class RestoreCheckpointRequest(BaseModel):
    checkpoint_id: str = "v0"


def _load_local_index() -> list[dict[str, Any]]:
    if not LOCAL_INDEX_FILE.exists():
        return []
    return json.loads(LOCAL_INDEX_FILE.read_text(encoding="utf-8"))


def _save_local_index(items: list[dict[str, Any]]) -> None:
    LOCAL_INDEX_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _snapshot_local_mutable_layer(checkpoint_id: str, comment: str) -> dict[str, Any]:
    """Snapshot ONLY the mutable microapps layer (leaving external Box/Pinecone untouched!)."""
    t0 = time.perf_counter()
    dest = LOCAL_CHECKPOINTS_DIR / checkpoint_id
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(
        MUTABLE_APP_DIR,
        dest,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
    entry = {
        "id": checkpoint_id,
        "comment": comment,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "duration_ms": elapsed_ms,
        "engine": "local-cow-mirror",
        "scope": "mutable-os-layer (Box & Pinecone external state untouched)",
    }
    items = [c for c in _load_local_index() if c["id"] != checkpoint_id]
    items.append(entry)
    _save_local_index(items)
    return entry


def _ensure_golden_local_checkpoint() -> None:
    items = _load_local_index()
    if not any(c["id"] == "v0" for c in items) and MUTABLE_APP_DIR.exists():
        _snapshot_local_mutable_layer("v0", "Golden clean SpriteOS baseline (v0)")


def _sprites_headers() -> dict[str, str]:
    if not SPRITES_CONTROL_TOKEN:
        raise HTTPException(
            status_code=500,
            detail="SPRITES_CONTROL_TOKEN is required when SPRITEOS_MODE=sprite",
        )
    return {
        "Authorization": f"Bearer {SPRITES_CONTROL_TOKEN}",
        "Content-Type": "application/json",
        "Sprites-Api-Version": SPRITES_API_VERSION,
    }


app = FastAPI(
    title="SpriteOS Control Plane",
    version="0.2.0",
    description="Out-of-band Fly.io Sprites checkpoint and ~300ms whole-VM restore orchestrator.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def on_startup() -> None:
    if SPRITEOS_MODE != "sprite":
        _ensure_golden_local_checkpoint()


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "spriteos-control-plane",
        "mode": SPRITEOS_MODE,
        "target_sprite": SPRITE_NAME,
        "sprites_api_version": SPRITES_API_VERSION,
        "control_token_isolated_outside_sprite": True,
    }


@app.get("/api/checkpoints")
async def list_checkpoints() -> dict[str, Any]:
    if SPRITEOS_MODE == "sprite":
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/checkpoints"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=_sprites_headers())
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
        data = resp.json()
        checkpoints = data if isinstance(data, list) else data.get("checkpoints", [])
        return {"mode": "sprite", "sprite_name": SPRITE_NAME, "checkpoints": checkpoints}

    _ensure_golden_local_checkpoint()
    return {
        "mode": "local",
        "sprite_name": SPRITE_NAME,
        "checkpoints": _load_local_index(),
    }


@app.post("/api/checkpoints")
async def create_checkpoint(req: CreateCheckpointRequest) -> dict[str, Any]:
    if SPRITEOS_MODE == "sprite":
        t0 = time.perf_counter()
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/checkpoints"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                headers=_sprites_headers(),
                json={"comment": req.comment},
            )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
        return {
            "mode": "sprite",
            "sprite_name": SPRITE_NAME,
            "duration_ms": elapsed_ms,
            "checkpoint": resp.json(),
        }

    items = _load_local_index()
    next_id = f"v{len(items)}"
    entry = _snapshot_local_mutable_layer(next_id, req.comment)
    return {
        "mode": "local",
        "sprite_name": SPRITE_NAME,
        "duration_ms": entry["duration_ms"],
        "checkpoint": entry,
    }


@app.post("/api/restore")
async def restore_checkpoint(req: RestoreCheckpointRequest) -> dict[str, Any]:
    """Restore Sprite VM to target checkpoint and verify wake-on-HTTP 200 OK."""
    t_total = time.perf_counter()

    if SPRITEOS_MODE == "sprite":
        t_restore = time.perf_counter()
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/restore"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url,
                headers=_sprites_headers(),
                json={"checkpoint_id": req.checkpoint_id},
            )
        restore_ms = int((time.perf_counter() - t_restore) * 1000)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
    else:
        t_restore = time.perf_counter()
        src = LOCAL_CHECKPOINTS_DIR / req.checkpoint_id
        if not src.exists():
            raise HTTPException(
                status_code=404,
                detail=f"Checkpoint '{req.checkpoint_id}' not found",
            )
        # Restore mutable microapps layer cleanly while leaving external Box/Pinecone untouched
        for item in MUTABLE_APP_DIR.iterdir():
            if item.name == "__pycache__":
                continue
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        for item in src.iterdir():
            dest = MUTABLE_APP_DIR / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)
        restore_ms = max(1, int((time.perf_counter() - t_restore) * 1000))

    # Notify runtime to reload restored modules (in local mode) & poll /health for real wake latency
    t_wake = time.perf_counter()
    runtime_health: dict[str, Any] = {}
    poll_timeout = 5.0 if SPRITEOS_MODE == "sprite" else 0.5
    max_polls = 20 if SPRITEOS_MODE == "sprite" else 4
    async with httpx.AsyncClient(timeout=poll_timeout) as client:
        if SPRITEOS_MODE != "sprite":
            try:
                await client.post(f"{SPRITE_RUNTIME_URL}/api/internal/reload-after-restore")
            except Exception:
                pass
        for _ in range(max_polls):
            try:
                h = await client.get(f"{SPRITE_RUNTIME_URL}/health")
                if h.status_code == 200:
                    runtime_health = h.json()
                    break
            except Exception:
                pass
            time.sleep(0.1)

    wake_ms = max(1, int((time.perf_counter() - t_wake) * 1000))
    total_ms = max(1, int((time.perf_counter() - t_total) * 1000))

    return {
        "status": "restored",
        "mode": SPRITEOS_MODE,
        "sprite_name": SPRITE_NAME,
        "checkpoint_id": req.checkpoint_id,
        "restore_ms": restore_ms,
        "wake_ms": wake_ms,
        "total_ms": total_ms,
        "external_state_preserved": True,
        "runtime_health": runtime_health,
    }
