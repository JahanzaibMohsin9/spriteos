"""Automated pytest suite for SpriteOS Out-of-Band Control Plane (isolated tmp dirs)."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

import app.main as cp_main


def test_control_plane_health_and_isolation(tmp_path: Path, monkeypatch) -> None:
    mutable = tmp_path / "microapps"
    mutable.mkdir()
    (mutable / "vault_brief_health.py").write_text("MODULE_HEALTHY = True\n", encoding="utf-8")
    cps = tmp_path / "checkpoints"
    cps.mkdir()

    monkeypatch.setattr(cp_main, "MUTABLE_APP_DIR", mutable)
    monkeypatch.setattr(cp_main, "LOCAL_CHECKPOINTS_DIR", cps)
    monkeypatch.setattr(cp_main, "LOCAL_INDEX_FILE", cps / "index.json")

    client = TestClient(cp_main.app)
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["control_token_isolated_outside_sprite"] is True
    assert body["sprites_api_version"] == "2026-12-01"


def test_checkpoint_list_create_and_restore_cycle(tmp_path: Path, monkeypatch) -> None:
    mutable = tmp_path / "microapps"
    mutable.mkdir()
    health_file = mutable / "vault_brief_health.py"
    health_file.write_text("MODULE_HEALTHY = True\n", encoding="utf-8")
    cps = tmp_path / "checkpoints"
    cps.mkdir()

    monkeypatch.setattr(cp_main, "MUTABLE_APP_DIR", mutable)
    monkeypatch.setattr(cp_main, "LOCAL_CHECKPOINTS_DIR", cps)
    monkeypatch.setattr(cp_main, "LOCAL_INDEX_FILE", cps / "index.json")
    # Point runtime health poll at unreachable fast port or skip slow loop by checking restore mechanics
    client = TestClient(cp_main.app)

    lst = client.get("/api/checkpoints")
    assert lst.status_code == 200
    assert any(c["id"] == "v0" for c in lst.json()["checkpoints"])

    # Corrupt file after v0 checkpoint & add a generated file
    health_file.write_text("MODULE_HEALTHY = False\n", encoding="utf-8")
    (mutable / "extra_app.py").write_text("X = 1\n", encoding="utf-8")

    diff_dirty = client.get("/api/checkpoints/diff?base=v0")
    assert diff_dirty.status_code == 200
    d = diff_dirty.json()
    assert d["is_clean"] is False
    assert "extra_app.py" in d["added"]
    assert "vault_brief_health.py" in d["modified"]

    created = client.post("/api/checkpoints", json={"comment": "corrupted state v1"})
    assert created.status_code == 200

    # Restore v0 and prove file snapped back to MODULE_HEALTHY = True and diff is clean!
    restored = client.post("/api/restore", json={"checkpoint_id": "v0"})
    assert restored.status_code == 200
    assert restored.json()["status"] == "restored"
    assert "MODULE_HEALTHY = True" in health_file.read_text(encoding="utf-8")

    diff_clean = client.get("/api/checkpoints/diff?base=v0")
    assert diff_clean.status_code == 200
    assert diff_clean.json()["is_clean"] is True


def test_out_of_band_workos_guest_token_authority() -> None:
    client = TestClient(cp_main.app)
    mint = client.post(
        "/api/workos/guest-token",
        json={"app_slug": "vault-brief", "guest_label": "Judge"},
    )
    assert mint.status_code == 200
    body = mint.json()
    assert body["signed_outside_sprite"] is True
    token = body["token"]

    ok = client.post(
        "/api/workos/verify-token",
        json={"token": token, "required_app": "vault-brief"},
    )
    assert ok.status_code == 200 and ok.json()["valid"] is True

    denied = client.post(
        "/api/workos/verify-token",
        json={"token": token, "required_app": "app-forge"},
    )
    assert denied.status_code == 200 and denied.json()["valid"] is False

    forged = client.post(
        "/api/workos/verify-token",
        json={"token": token[:-4] + "0000", "required_app": "vault-brief"},
    )
    assert forged.status_code == 200 and forged.json()["valid"] is False
