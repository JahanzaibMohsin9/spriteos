"""SpriteOS Runtime — Persistent Personal Micro-App OS living inside a Fly.io Sprite (:8080)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from app.config import settings
from app.connectors.gateway import gateway_client
from app.connectors.partners import (
    compute_external_state_checksum,
    deepgram_adapter,
    pinecone_adapter,
    workos_adapter,
)
from app.microapps.app_forge import (
    BLUEPRINTS,
    execute_forged_app,
    forge_new_microapp,
    list_forged_apps,
)
from app.microapps.vault_brief import (
    add_vault_document,
    analyze_vault_documents,
    check_vault_brief_health,
    list_vault_files,
    search_cross_app_memory,
)
from app.microapps.voice_studio import (
    get_wav_chip_bytes,
    list_voice_presets,
    process_uploaded_audio,
    process_voice_preset,
)

SECRET_PATTERNS = re.compile(
    r"(BOX_TOKEN|PINECONE_API_KEY|DEEPGRAM_API_KEY|WORKOS_API_KEY|SPRITES_CONTROL_TOKEN|OPENAI_API_KEY|ANTHROPIC_API_KEY|GITHUB_TOKEN)",
    re.IGNORECASE,
)

STARTED_AT = time.monotonic()
LAST_CHAOS_REPORT: dict[str, Any] | None = None

app = FastAPI(
    title="SpriteOS Runtime",
    version="0.3.0",
    description="Self-growing personal micro-app OS running on a Fly.io Sprite with zero-secret connectors.",
)

origins = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryMemoryRequest(BaseModel):
    query: str


class AddDocumentRequest(BaseModel):
    filename: str
    content: str


class ForgeAppRequest(BaseModel):
    prompt: str = "Build a personal Habit Streak Board"
    blueprint_slug: str | None = None


class RunForgedAppRequest(BaseModel):
    add_item: str = ""


class MintGuestLinkRequest(BaseModel):
    app_slug: str = "vault-brief"
    guest_label: str = "Family / Judge Guest"


class VoicePresetRequest(BaseModel):
    preset_id: str


class SpeakRequest(BaseModel):
    text: str


class AuditCmdRequest(BaseModel):
    command: str


def audit_environment_secrets() -> list[str]:
    return sorted(k for k in os.environ.keys() if SECRET_PATTERNS.search(k))


async def _dispatch_voice_intent(intent: str, transcript: str) -> dict[str, Any]:
    dispatched: dict[str, Any] = {"intent": intent}
    if intent == "analyze_vault":
        try:
            dispatched["result"] = await analyze_vault_documents()
        except HTTPException as exc:
            dispatched["error"] = exc.detail
    elif intent.startswith("forge_app:"):
        bp_slug = intent.split(":", 1)[1]
        dispatched["result"] = await forge_new_microapp(
            prompt=transcript, blueprint_slug=bp_slug
        )
    elif intent.startswith("search_memory:"):
        q = intent.split(":", 1)[1]
        dispatched["result"] = await search_cross_app_memory(q)
    elif intent.startswith("rewind_os:"):
        cp_id = intent.split(":", 1)[1]
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    f"{settings.control_plane_url}/api/restore",
                    json={"checkpoint_id": cp_id},
                )
                if r.status_code == 200:
                    dispatched["result"] = r.json()
                else:
                    dispatched["error"] = f"Control plane returned HTTP {r.status_code}: {r.text}"
        except Exception as exc:
            dispatched["error"] = f"Control plane restore unavailable: {exc}"
    return dispatched


@app.get("/health")
async def health() -> dict[str, Any]:
    leaked = audit_environment_secrets()
    vb_ok, vb_reason = check_vault_brief_health()
    return {
        "status": "ok" if vb_ok else "degraded",
        "service": "spriteos-runtime",
        "mode": settings.spriteos_mode,
        "sprite_name": settings.sprite_name,
        "uptime_ms": int((time.monotonic() - STARTED_AT) * 1000),
        "secrets_in_env": len(leaked),
        "leaked_keys": leaked,
        "vault_brief_healthy": vb_ok,
        "vault_brief_error": vb_reason or None,
        "external_state_checksum": compute_external_state_checksum(),
        "forged_apps_count": len(list_forged_apps()),
    }


@app.get("/api/internal/manifest")
async def internal_manifest() -> dict[str, str]:
    """Read-only SHA-256 manifest of mutable microapps dir for live Sprite checkpoint diffs."""
    root = Path(__file__).resolve().parent / "microapps"
    manifest: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".pyc"):
            rel = p.relative_to(root).as_posix()
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    return manifest


@app.get("/api/status")
async def full_status() -> dict[str, Any]:
    leaked = audit_environment_secrets()
    vb_ok, vb_reason = check_vault_brief_health()
    return {
        "sprite_name": settings.sprite_name,
        "mode": settings.spriteos_mode,
        "secrets_in_env": len(leaked),
        "external_state_checksum": compute_external_state_checksum(),
        "connectors": gateway_client.list_connectors_status(),
        "gateway_telemetry": gateway_client.get_telemetry(limit=25),
        "microapps": [
            {
                "slug": "vault-brief",
                "name": "Vault Brief",
                "partners": ["Box", "Pinecone"],
                "status": "healthy" if vb_ok else "crashed",
                "error": vb_reason or None,
                "builtin": True,
            },
            {
                "slug": "voice-studio",
                "name": "Voice Studio",
                "partners": ["Deepgram", "Pinecone", "Native Linux Audio"],
                "status": "healthy",
                "error": None,
                "builtin": True,
            },
            {
                "slug": "app-forge",
                "name": "App Forge",
                "partners": ["Fly.io Checkpoints", "Pinecone", "WorkOS"],
                "status": "healthy",
                "error": None,
                "builtin": True,
            },
            *list_forged_apps(),
        ],
        "last_chaos_report": LAST_CHAOS_REPORT,
        "pinecone_memories_count": len(await pinecone_adapter.list_all()),
    }


@app.post("/api/internal/reload-after-restore")
async def reload_after_restore() -> dict[str, Any]:
    global LAST_CHAOS_REPORT
    vb_ok, vb_reason = check_vault_brief_health()
    if vb_ok:
        LAST_CHAOS_REPORT = None
    return {"reloaded": True, "vault_brief_healthy": vb_ok, "reason": vb_reason}


# ---------------------------------------------------------------------------
# Micro-App #1: Vault Brief (Box + Pinecone)
# ---------------------------------------------------------------------------
@app.get("/api/apps/vault-brief/files")
async def api_vault_files() -> dict[str, Any]:
    return await list_vault_files()


@app.post("/api/apps/vault-brief/documents")
async def api_vault_add_document(req: AddDocumentRequest) -> dict[str, Any]:
    return await add_vault_document(req.filename, req.content)


@app.post("/api/apps/vault-brief/analyze")
async def api_vault_analyze() -> dict[str, Any]:
    return await analyze_vault_documents()


@app.post("/api/apps/vault-brief/query")
async def api_vault_query(req: QueryMemoryRequest) -> dict[str, Any]:
    return await search_cross_app_memory(req.query)


@app.get("/api/memory")
async def api_list_memories() -> dict[str, Any]:
    return {"memories": await pinecone_adapter.list_all()}


# ---------------------------------------------------------------------------
# Micro-App #2: Voice Studio (Deepgram + Native Audio + Pinecone)
# ---------------------------------------------------------------------------
@app.get("/api/apps/voice-studio/presets")
async def api_voice_presets() -> dict[str, Any]:
    return {"presets": list_voice_presets()}


@app.get("/api/apps/voice-studio/chip/{preset_id}.wav")
async def api_voice_chip_wav(preset_id: str) -> Response:
    try:
        raw = get_wav_chip_bytes(preset_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(content=raw, media_type="audio/wav")


@app.post("/api/apps/voice-studio/run-preset")
async def api_run_voice_preset(req: VoicePresetRequest) -> dict[str, Any]:
    try:
        result = await process_voice_preset(req.preset_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    dispatched = await _dispatch_voice_intent(
        result["recommended_intent"], result["deepgram"]["transcript"]
    )
    return {**result, "dispatched": dispatched}


@app.post("/api/apps/voice-studio/upload")
async def api_upload_voice(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    result = await process_uploaded_audio(raw, file.content_type or "audio/wav")
    dispatched = await _dispatch_voice_intent(
        result["recommended_intent"], result["deepgram"]["transcript"]
    )
    return {**result, "dispatched": dispatched}


@app.post("/api/apps/voice-studio/speak")
async def api_voice_speak(req: SpeakRequest) -> Any:
    audio_bytes = await deepgram_adapter.synthesize_speech(req.text)
    if audio_bytes:
        return Response(content=audio_bytes, media_type="audio/mpeg")
    return {
        "mode": settings.spriteos_mode,
        "provider": "deepgram-aura-2",
        "text": req.text[:600],
        "client_speech_fallback": True,
    }


# ---------------------------------------------------------------------------
# Micro-App #3: App Forge (Self-Growing Personal Micro-Apps)
# ---------------------------------------------------------------------------
@app.get("/api/apps/app-forge/blueprints")
async def api_forge_blueprints() -> dict[str, Any]:
    return {
        "blueprints": [{"slug": k, **v} for k, v in BLUEPRINTS.items()],
        "forged_apps": list_forged_apps(),
    }


@app.post("/api/apps/app-forge/create")
async def api_forge_create(req: ForgeAppRequest) -> dict[str, Any]:
    return await forge_new_microapp(prompt=req.prompt, blueprint_slug=req.blueprint_slug)


@app.post("/api/apps/generated/{slug}/run")
async def api_run_forged(slug: str, req: RunForgedAppRequest) -> dict[str, Any]:
    try:
        return execute_forged_app(slug, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ---------------------------------------------------------------------------
# Chaos & Zero-Secret Proof Engine (Real Subprocess Execution Inside Sprite)
# ---------------------------------------------------------------------------
@app.post("/api/chaos/rogue-update")
async def api_chaos_rogue_update() -> dict[str, Any]:
    """Execute a real hostile probe subprocess inside the Sprite VM."""
    global LAST_CHAOS_REPORT
    runtime_dir = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, "-m", "app.chaos.rogue_probe"],
        cwd=str(runtime_dir),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise HTTPException(
            status_code=500,
            detail=f"Rogue probe subprocess failed: {proc.stderr}",
        )

    report = json.loads(proc.stdout.strip().splitlines()[-1])
    report["external_state_checksum_after_attack"] = compute_external_state_checksum()
    LAST_CHAOS_REPORT = report

    await workos_adapter.record_audit_event(
        action="spriteos.chaos.rogue_update_contained",
        actor="rogue-subprocess@sprite",
        target="microapp:vault-brief",
        metadata={"secrets_harvested": report["secrets_found"], "crash_injected": report["crash_injected"]},
    )
    return report


@app.post("/api/chaos/audit-cmd")
async def api_chaos_audit_cmd(req: AuditCmdRequest) -> dict[str, Any]:
    """Allowlisted read-only forensic inspection commands inside the Sprite VM."""
    cmd = req.command.strip().lower()
    if cmd == "env-audit":
        leaked = audit_environment_secrets()
        return {
            "command": "env | grep -iE 'BOX|PINECONE|DEEPGRAM|WORKOS|SPRITES_CONTROL|API_KEY|TOKEN'",
            "exit_code": 0,
            "stdout": (
                f"Checked {len(os.environ)} process environment variables.\n"
                f"Matches found: {len(leaked)}\n"
                + ("(empty — 0 provider secrets inside Sprite VM)" if not leaked else "\n".join(leaked))
            ),
        }
    if cmd == "list-generated":
        files = sorted(p.name for p in settings.generated_apps_dir.glob("*") if not p.name.startswith("__"))
        return {
            "command": "ls -la app/microapps/generated/",
            "exit_code": 0,
            "stdout": "\n".join(files) if files else "(no forged micro-apps yet — use App Forge to create one!)",
        }
    if cmd == "connectors-discover":
        conns = gateway_client.list_connectors_status()
        lines = [f"{c['partner']:10s} -> {c['gateway_url']} (auth_inside_sprite=None)" for c in conns]
        return {
            "command": "sprite-env connectors list",
            "exit_code": 0,
            "stdout": "\n".join(lines),
        }
    raise HTTPException(status_code=400, detail=f"Command '{cmd}' not in read-only audit allowlist")


# ---------------------------------------------------------------------------
# WorkOS Scoped Guest Sharing & Audit Logs (Token Signing Delegated Outside Sprite)
# ---------------------------------------------------------------------------
@app.post("/api/workos/guest-link")
async def api_mint_guest_link(req: MintGuestLinkRequest) -> dict[str, Any]:
    return await workos_adapter.mint_scoped_guest_token(
        app_slug=req.app_slug, guest_label=req.guest_label
    )


@app.get("/api/workos/guest-preview/{app_slug}")
async def api_guest_preview(
    app_slug: str,
    x_workos_guest_token: str = Header(default=""),
) -> dict[str, Any]:
    ok, reason = await workos_adapter.verify_guest_token(x_workos_guest_token, required_app=app_slug)
    if not ok:
        raise HTTPException(status_code=403, detail={"error": "WORKOS_SCOPE_DENIED", "message": reason})

    if app_slug == "vault-brief":
        data = await list_vault_files()
        return {"guest_access": "granted", "scope": f"{app_slug}:read", "data": data}
    return {"guest_access": "granted", "scope": f"{app_slug}:read", "data": {"message": f"Read-only view of {app_slug}"}}


@app.get("/api/workos/audit-logs")
async def api_audit_logs() -> dict[str, Any]:
    return {"events": await workos_adapter.list_audit_logs(limit=25)}
