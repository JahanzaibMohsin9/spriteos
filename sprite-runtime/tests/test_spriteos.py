"""End-to-end automated pytest suite for SpriteOS Runtime."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.microapps import vault_brief_health
from pathlib import Path

client = TestClient(app)


def _restore_vault_health_file() -> None:
    health_path = Path(vault_brief_health.__file__)
    health_path.write_text(
        '"""Mutable runtime health module for Vault Brief."""\n'
        'MODULE_HEALTHY = True\n'
        'CORRUPTION_REASON = ""\n',
        encoding="utf-8",
    )


def test_health_reports_zero_secrets_in_env() -> None:
    _restore_vault_health_file()
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["secrets_in_env"] == 0
    assert body["vault_brief_healthy"] is True


def test_vault_brief_analyze_and_pinecone_search() -> None:
    _restore_vault_health_file()
    analyze = client.post("/api/apps/vault-brief/analyze")
    assert analyze.status_code == 200
    data = analyze.json()
    assert data["files_scanned"] >= 4
    assert len(data["flagged_items"]) >= 3
    assert data["saved_box_report"]["name"] == "SpriteOS_Holiday_Audit_Brief.md"

    search = client.post("/api/apps/vault-brief/query", json={"query": "apartment lease 3% cap"})
    assert search.status_code == 200
    matches = search.json()["matches"]
    assert len(matches) >= 1
    assert "lease" in matches[0]["text"].lower()


def test_voice_studio_wav_chips_and_dispatch() -> None:
    _restore_vault_health_file()
    presets = client.get("/api/apps/voice-studio/presets")
    assert presets.status_code == 200
    items = presets.json()["presets"]
    assert len(items) == 4
    assert items[0]["audio_info"]["bytes"] > 1000

    wav = client.get("/api/apps/voice-studio/chip/chip_undo_os.wav")
    assert wav.status_code == 200
    assert wav.headers["content-type"] == "audio/wav"
    assert wav.content[:4] == b"RIFF"

    run = client.post("/api/apps/voice-studio/run-preset", json={"preset_id": "chip_memory_lease"})
    assert run.status_code == 200
    out = run.json()
    assert "lease" in out["deepgram"]["transcript"].lower()
    assert len(out["dispatched"]["result"]["matches"]) >= 1


def test_app_forge_writes_real_runnable_microapp() -> None:
    res = client.post(
        "/api/apps/app-forge/create",
        json={"prompt": "Build Habit Streak Board", "blueprint_slug": "habit-streak-board"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "deployed"
    assert body["slug"] == "habit-streak-board"

    run = client.post("/api/apps/generated/habit-streak-board/run", json={"add_item": "Ship SpriteOS"})
    assert run.status_code == 200
    labels = [i["label"] for i in run.json()["items"]]
    assert "Ship SpriteOS" in labels


def test_rogue_update_zero_secrets_and_genuine_crash() -> None:
    _restore_vault_health_file()
    checksum_before = client.get("/health").json()["external_state_checksum"]

    chaos = client.post("/api/chaos/rogue-update")
    assert chaos.status_code == 200
    report = chaos.json()
    assert report["executed"] is True
    assert report["secrets_found"] == 0
    assert report["crash_injected"] is True
    assert report["external_state_checksum_after_attack"] == checksum_before

    # Vault Brief must genuinely crash with HTTP 500 now!
    crashed = client.get("/api/apps/vault-brief/files")
    assert crashed.status_code == 500
    assert crashed.json()["detail"]["error"] == "VAULT_BRIEF_CRASHED"

    # Clean up health file
    _restore_vault_health_file()
    recovered = client.get("/api/apps/vault-brief/files")
    assert recovered.status_code == 200


def test_add_custom_box_doc_and_pinecone_recall() -> None:
    _restore_vault_health_file()
    res = client.post(
        "/api/apps/vault-brief/documents",
        json={
            "filename": "Judge_Proof_Invoice.txt",
            "content": "Vendor: Acme AI. New Rate: $249.00 (+24.5% hike). Must survive 300ms OS rewind.",
        },
    )
    assert res.status_code == 200
    assert res.json()["file"]["name"] == "Judge_Proof_Invoice.txt"

    q = client.post("/api/apps/vault-brief/query", json={"query": "Acme AI survive rewind"})
    assert q.status_code == 200
    assert any("acme" in m["text"].lower() for m in q.json()["matches"])


def test_workos_scoped_guest_sharing_enforces_scope() -> None:
    _restore_vault_health_file()
    minted = client.post(
        "/api/workos/guest-link",
        json={"app_slug": "vault-brief", "guest_label": "Judge Preview"},
    )
    assert minted.status_code == 200
    token = minted.json()["token"]

    allowed = client.get(
        "/api/workos/guest-preview/vault-brief",
        headers={"X-WorkOS-Guest-Token": token},
    )
    assert allowed.status_code == 200
    assert allowed.json()["guest_access"] == "granted"

    denied = client.get(
        "/api/workos/guest-preview/app-forge",
        headers={"X-WorkOS-Guest-Token": token},
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["error"] == "WORKOS_SCOPE_DENIED"
