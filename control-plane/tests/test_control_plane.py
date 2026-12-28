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

    # Corrupt file after v0 checkpoint
    health_file.write_text("MODULE_HEALTHY = False\n", encoding="utf-8")
    created = client.post("/api/checkpoints", json={"comment": "corrupted state v1"})
    assert created.status_code == 200

    # Restore v0 and prove file snapped back to MODULE_HEALTHY = True
    restored = client.post("/api/restore", json={"checkpoint_id": "v0"})
    assert restored.status_code == 200
    assert restored.json()["status"] == "restored"
    assert "MODULE_HEALTHY = True" in health_file.read_text(encoding="utf-8")
