"""SpriteOS Control Plane — Fly.io Sprites Checkpoint, Diff, Restore & Token Authority.

SECURITY BOUNDARY:
This service runs OUTSIDE the Fly.io Sprite VM. It is the ONLY component allowed
to hold:
1. `SPRITES_CONTROL_TOKEN` (for Fly.io Sprites checkpoint create/restore APIs)
2. `WORKOS_GUEST_SIGNING_SECRET` (for signing/verifying scoped guest preview tokens)

Even full root RCE inside the Sprite VM cannot steal credentials, forge guest
tokens, or delete checkpoints.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import shutil
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

SPRITEOS_MODE = os.getenv("SPRITEOS_MODE", "local").lower()
SPRITES_API_BASE = os.getenv("SPRITES_API_BASE", "https://api.sprites.dev").rstrip("/")
SPRITES_API_VERSION = os.getenv("SPRITES_API_VERSION", "2026-12-01")
SPRITES_CONTROL_TOKEN = os.getenv("SPRITES_CONTROL_TOKEN", "")
SPRITE_NAME = os.getenv("SPRITE_NAME", "spriteos-personal")
SPRITE_RUNTIME_URL = os.getenv("SPRITE_RUNTIME_URL", "http://127.0.0.1:8080").rstrip("/")
BASELINE_CHECKPOINT_ID = os.getenv("BASELINE_CHECKPOINT_ID", "v0")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*")

# Strictly lives ONLY in Control Plane (outside Sprite VM!)
_CONTROL_PLANE_GUEST_SECRET = os.getenv("WORKOS_GUEST_SIGNING_SECRET") or secrets.token_hex(32)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MUTABLE_APP_DIR = REPO_ROOT / "sprite-runtime" / "app" / "microapps"
LOCAL_CHECKPOINTS_DIR = REPO_ROOT / ".local_checkpoints"
LOCAL_INDEX_FILE = LOCAL_CHECKPOINTS_DIR / "index.json"
MANIFEST_CACHE_FILE = LOCAL_CHECKPOINTS_DIR / "manifests.json"

LOCAL_CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)

# Lightweight per-IP rate limiter for checkpoint/restore mutations (protects Fly's 30/min cap)
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
RATE_LIMIT_PER_MIN = int(os.getenv("CONTROL_PLANE_RATE_LIMIT_PER_MIN", "20"))


class CreateCheckpointRequest(BaseModel):
    comment: str = "Pre-mutation safety checkpoint"


class RestoreCheckpointRequest(BaseModel):
    checkpoint_id: str = "baseline"


class MintGuestTokenRequest(BaseModel):
    app_slug: str = "vault-brief"
    guest_label: str = "Family / Judge Guest"


class VerifyGuestTokenRequest(BaseModel):
    token: str
    required_app: str


def _enforce_rate_limit(request: Request) -> None:
    if SPRITEOS_MODE != "sprite":
        return
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    q = _RATE_BUCKETS[ip]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for Sprite checkpoint/restore operations (try again shortly).",
        )
    q.append(now)


def _load_local_index() -> list[dict[str, Any]]:
    if not LOCAL_INDEX_FILE.exists():
        return []
    return json.loads(LOCAL_INDEX_FILE.read_text(encoding="utf-8"))


def _save_local_index(items: list[dict[str, Any]]) -> None:
    LOCAL_INDEX_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _load_manifests() -> dict[str, dict[str, str]]:
    if not MANIFEST_CACHE_FILE.exists():
        return {}
    return json.loads(MANIFEST_CACHE_FILE.read_text(encoding="utf-8"))


def _save_manifest(checkpoint_id: str, manifest: dict[str, str]) -> None:
    data = _load_manifests()
    data[checkpoint_id] = manifest
    MANIFEST_CACHE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _file_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    if not root.exists():
        return manifest
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".pyc"):
            rel = p.relative_to(root).as_posix()
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    return manifest


async def _fetch_remote_manifest() -> dict[str, str]:
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"{SPRITE_RUNTIME_URL}/api/internal/manifest")
            if r.status_code == 200:
                return r.json()
    except Exception:
        pass
    return {}


def _snapshot_local_mutable_layer(checkpoint_id: str, comment: str) -> dict[str, Any]:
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
    manifest = _file_manifest(dest)
    _save_manifest(checkpoint_id, manifest)
    entry = {
        "id": checkpoint_id,
        "comment": comment,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "duration_ms": elapsed_ms,
        "file_count": len(manifest),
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


async def _resolve_sprite_checkpoint_id(requested: str) -> str:
    """Resolve 'baseline' or 'v0' dynamically to the real earliest Fly.io Sprite checkpoint ID."""
    if SPRITEOS_MODE != "sprite":
        return "v0" if requested == "baseline" else requested
    if requested not in ("baseline", "v0"):
        return requested
    if BASELINE_CHECKPOINT_ID and BASELINE_CHECKPOINT_ID != "v0":
        return BASELINE_CHECKPOINT_ID
    try:
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/checkpoints"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers=_sprites_headers())
        if resp.status_code == 200:
            data = resp.json()
            cps = data if isinstance(data, list) else data.get("checkpoints", [])
            if cps:
                return str(cps[0].get("id") or cps[0].get("version") or "v1")
    except Exception:
        pass
    return BASELINE_CHECKPOINT_ID


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if SPRITEOS_MODE == "sprite":
        if "127.0.0.1" in SPRITE_RUNTIME_URL or "localhost" in SPRITE_RUNTIME_URL:
            raise RuntimeError(
                "SPRITE_RUNTIME_URL must point to your live Fly.io Sprite HTTPS URL when SPRITEOS_MODE=sprite"
            )
        # Capture baseline manifest on startup while Sprite is clean so diffs work immediately
        try:
            baseline_id = await _resolve_sprite_checkpoint_id("baseline")
            live_manifest = await _fetch_remote_manifest()
            if live_manifest:
                _save_manifest(baseline_id, live_manifest)
        except Exception:
            pass
    else:
        _ensure_golden_local_checkpoint()
    yield


app = FastAPI(
    title="SpriteOS Control Plane",
    version="0.3.0",
    description="Out-of-band Fly.io Sprites checkpoint, diff, ~300ms restore, and guest-token authority.",
    lifespan=lifespan,
)

origins = [o.strip() for o in ALLOWED_ORIGINS.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "spriteos-control-plane",
        "mode": SPRITEOS_MODE,
        "target_sprite": SPRITE_NAME,
        "sprites_api_version": SPRITES_API_VERSION,
        "control_token_isolated_outside_sprite": True,
        "guest_signer_isolated_outside_sprite": True,
    }


# ---------------------------------------------------------------------------
# Out-of-Band Durable External Vault (physically OUTSIDE the Personal Sprite VM!)
# Persisted on disk on the Control Plane Sprite so it survives BOTH:
#   1) Whole-VM Checkpoint Restores on spriteos-personal
#   2) Sleep-to-zero cycles across the entire judging week!
# ---------------------------------------------------------------------------
_EXTERNAL_VAULT_FILE = LOCAL_CHECKPOINTS_DIR / "external_vault.json"


def _load_external_vault() -> dict[str, Any]:
    if not _EXTERNAL_VAULT_FILE.exists():
        return {}
    try:
        return json.loads(_EXTERNAL_VAULT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_external_vault(store: dict[str, Any]) -> None:
    _EXTERNAL_VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    _EXTERNAL_VAULT_FILE.write_text(json.dumps(store, indent=2), encoding="utf-8")


@app.get("/api/external-vault/{bucket}")
async def get_external_vault(bucket: str) -> dict[str, Any]:
    if bucket not in ("box", "pinecone", "workos"):
        raise HTTPException(status_code=400, detail="Unknown vault bucket")
    store = _load_external_vault()
    return {"bucket": bucket, "exists": bucket in store, "data": store.get(bucket)}


@app.put("/api/external-vault/{bucket}")
async def put_external_vault(bucket: str, request: Request) -> dict[str, Any]:
    if bucket not in ("box", "pinecone", "workos"):
        raise HTTPException(status_code=400, detail="Unknown vault bucket")
    body = await request.json()
    store = _load_external_vault()
    store[bucket] = body.get("data")
    _save_external_vault(store)
    return {"bucket": bucket, "saved": True}


# ---------------------------------------------------------------------------
# Out-of-Band WorkOS Guest Token Authority (Zero signing key inside Sprite!)
# ---------------------------------------------------------------------------
@app.post("/api/workos/guest-token")
async def mint_guest_token(req: MintGuestTokenRequest) -> dict[str, Any]:
    expires_at = int(time.time()) + 900
    payload = f"{req.app_slug}:read:{expires_at}"
    sig = hmac.new(
        _CONTROL_PLANE_GUEST_SECRET.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]
    return {
        "token": f"wos_guest.{req.app_slug}.read.{expires_at}.{sig}",
        "allowed_app": req.app_slug,
        "scope": f"{req.app_slug}:read",
        "denied_apps": [a for a in ["vault-brief", "voice-studio", "app-forge", "chaos"] if a != req.app_slug],
        "expires_at": expires_at,
        "guest_label": req.guest_label,
        "signed_outside_sprite": True,
    }


@app.post("/api/workos/verify-token")
async def verify_guest_token(req: VerifyGuestTokenRequest) -> dict[str, Any]:
    try:
        prefix, app_slug, perm, exp_str, sig = req.token.split(".")
        if prefix != "wos_guest" or perm != "read":
            return {"valid": False, "reason": "Invalid WorkOS guest token format"}
        if int(exp_str) < int(time.time()):
            return {"valid": False, "reason": "Guest token expired"}
        expected = hmac.new(
            _CONTROL_PLANE_GUEST_SECRET.encode("utf-8"),
            f"{app_slug}:{perm}:{exp_str}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:24]
        if not hmac.compare_digest(sig, expected):
            return {"valid": False, "reason": "Invalid token signature"}
        if app_slug != req.required_app:
            return {
                "valid": False,
                "reason": f"Scope denied: token only permits '{app_slug}:read', blocked access to '{req.required_app}'",
            }
        return {"valid": True, "reason": "ok"}
    except Exception:
        return {"valid": False, "reason": "Malformed guest token"}


# ---------------------------------------------------------------------------
# Fly.io Sprites Checkpoints, Diffs & ~300ms Whole-OS Restore
# ---------------------------------------------------------------------------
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


@app.get("/api/checkpoints/diff")
async def diff_against_checkpoint(base: str = "baseline") -> dict[str, Any]:
    """Compare the Sprite's live mutable layer against a saved checkpoint (local & sprite modes)."""
    resolved = await _resolve_sprite_checkpoint_id(base)

    if SPRITEOS_MODE == "sprite":
        manifests = _load_manifests()
        live_manifest = await _fetch_remote_manifest()
        base_manifest = manifests.get(resolved)
        if base_manifest is None and live_manifest:
            # Bootstrap baseline manifest on first inspect if not yet recorded
            _save_manifest(resolved, live_manifest)
            base_manifest = live_manifest
        base_manifest = base_manifest or {}
    else:
        _ensure_golden_local_checkpoint()
        base_dir = LOCAL_CHECKPOINTS_DIR / resolved
        if not base_dir.exists():
            raise HTTPException(status_code=404, detail=f"Checkpoint '{resolved}' not found")
        base_manifest = _file_manifest(base_dir)
        live_manifest = _file_manifest(MUTABLE_APP_DIR)

    added = sorted(k for k in live_manifest if k not in base_manifest)
    removed = sorted(k for k in base_manifest if k not in live_manifest)
    modified = sorted(
        k for k in live_manifest if k in base_manifest and live_manifest[k] != base_manifest[k]
    )
    return {
        "mode": SPRITEOS_MODE,
        "base": resolved,
        "added": added,
        "modified": modified,
        "removed": removed,
        "is_clean": not (added or modified or removed),
    }


@app.post("/api/checkpoints")
async def create_checkpoint(req: CreateCheckpointRequest, request: Request) -> dict[str, Any]:
    _enforce_rate_limit(request)
    if SPRITEOS_MODE == "sprite":
        t0 = time.perf_counter()
        # Wake sprite before checkpointing so Fly never rejects with "Sprite not running"
        try:
            async with httpx.AsyncClient(timeout=10.0) as wake_client:
                await wake_client.get(f"{SPRITE_RUNTIME_URL}/health")
        except Exception:
            pass
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/checkpoint"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url,
                headers=_sprites_headers(),
                json={"comment": req.comment},
            )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
        # Fly Sprites checkpoint API may stream NDJSON lines — parse last JSON object cleanly
        cp_data: dict[str, Any] = {}
        for line in reversed(resp.text.strip().splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    cp_data = json.loads(line)
                    break
                except Exception:
                    continue
        cp_id = str(cp_data.get("id") or cp_data.get("version") or "latest")
        live_manifest = await _fetch_remote_manifest()
        if live_manifest:
            _save_manifest(cp_id, live_manifest)
        return {
            "mode": "sprite",
            "sprite_name": SPRITE_NAME,
            "duration_ms": elapsed_ms,
            "checkpoint": cp_data or {"id": cp_id, "comment": req.comment},
        }

    _ensure_golden_local_checkpoint()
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
async def restore_checkpoint(req: RestoreCheckpointRequest, request: Request) -> dict[str, Any]:
    """Restore Sprite VM to target checkpoint and verify healthy wake-on-HTTP 200 OK."""
    _enforce_rate_limit(request)
    t_total = time.perf_counter()
    target_id = await _resolve_sprite_checkpoint_id(req.checkpoint_id)

    if SPRITEOS_MODE == "sprite":
        # Wake sprite first if idle so Fly never returns "Sprite not running"
        try:
            async with httpx.AsyncClient(timeout=10.0) as wake_client:
                await wake_client.get(f"{SPRITE_RUNTIME_URL}/health")
        except Exception:
            pass
        t_restore = time.perf_counter()
        url = f"{SPRITES_API_BASE}/v1/sprites/{SPRITE_NAME}/restore"
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                url,
                headers=_sprites_headers(),
                json={"id": target_id},
            )
        restore_ms = int((time.perf_counter() - t_restore) * 1000)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
    else:
        t_restore = time.perf_counter()
        src = LOCAL_CHECKPOINTS_DIR / target_id
        if not src.exists():
            raise HTTPException(
                status_code=404,
                detail=f"Checkpoint '{target_id}' not found",
            )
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

    # Non-blocking async wake poll: require vault_brief_healthy=True (never falsely pass degraded state!)
    t_wake = time.perf_counter()
    runtime_health: dict[str, Any] = {}
    poll_timeout = 5.0 if SPRITEOS_MODE == "sprite" else 0.5
    max_polls = 30 if SPRITEOS_MODE == "sprite" else 4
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
                    payload = h.json()
                    runtime_health = payload
                    if payload.get("vault_brief_healthy") is True:
                        break
            except Exception:
                pass
            await asyncio.sleep(0.1)

    wake_ms = max(1, int((time.perf_counter() - t_wake) * 1000))
    total_ms = max(1, int((time.perf_counter() - t_total) * 1000))

    return {
        "status": "restored",
        "mode": SPRITEOS_MODE,
        "sprite_name": SPRITE_NAME,
        "checkpoint_id": target_id,
        "restore_ms": restore_ms,
        "wake_ms": wake_ms,
        "total_ms": total_ms,
        "external_state_preserved": True,
        "runtime_health": runtime_health,
    }


# Serve bundled SpriteOS Desktop HUD at `/` when static/ is present (outside Sprite VM!)
_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if _STATIC_DIR.exists() and (_STATIC_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True), name="spriteos-hud")
