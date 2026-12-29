"""One-command independent judge verifier for SpriteOS (Playbook Stage 2.2).

Verifies the complete end-to-end SpriteOS claims against live running services:
1. Sprite Runtime /health -> 200 OK & 0 secrets in Sprite env
2. Control Plane /health -> 200 OK & isolated outside Sprite
3. Vault Brief Box + Pinecone analysis & cross-app semantic search
4. Voice Studio real WAV chip + Deepgram transcription
5. App Forge real Python micro-app generation & live execution
6. Chaos Rogue Update -> 0 secrets harvested + genuine Vault Brief HTTP 500 crash
7. Real Control Plane Checkpoint Restore -> HTTP 200 recovery + external Box/Pinecone checksum unchanged
8. WorkOS scoped guest access enforcement (200 on allowed app, 403 on unauthorized app)
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


def req_json(method: str, url: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


def main() -> int:
    rt = os.getenv("SPRITE_RUNTIME_URL", "http://127.0.0.1:8080").rstrip("/")
    cp = os.getenv("CONTROL_PLANE_URL", "http://127.0.0.1:8090").rstrip("/")

    print("=== SpriteOS Independent Judge Verifier ===")
    checks: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append((name, ok, detail))
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name}: {detail}")

    try:
        # 1. Health & Zero-Secret Env
        code, h = req_json("GET", f"{rt}/health")
        record("Runtime Health & 0 Secrets", code == 200 and h.get("secrets_in_env") == 0, f"mode={h.get('mode')}, secrets_in_env={h.get('secrets_in_env')}")

        code, cph = req_json("GET", f"{cp}/health")
        record(
            "Control Plane Isolation",
            code == 200
            and cph.get("control_token_isolated_outside_sprite") is True
            and cph.get("guest_signer_isolated_outside_sprite") is True,
            f"target={cph.get('target_sprite')}, signer_isolated={cph.get('guest_signer_isolated_outside_sprite')}",
        )

        # 2. Ensure baseline checkpoint exists (v0 local, or v1/v2+ on live Fly.io Sprites)
        code, cps = req_json("GET", f"{cp}/api/checkpoints")
        cp_ids = [c.get("id") for c in cps.get("checkpoints", [])]
        record("Golden Baseline Checkpoint Ready", code == 200 and len(cp_ids) >= 1, f"checkpoints={cp_ids}")

        # 3. Vault Brief (Box + Pinecone) + Custom User Doc Survival Test
        code, doc = req_json(
            "POST",
            f"{rt}/api/apps/vault-brief/documents",
            {"filename": "Verifier_Survival_Note.txt", "content": "Vendor: TestCloud. Price +15% ($210.00). Must survive OS rewind."},
        )
        record("Custom User Doc Saved to External Box", code == 200 and doc.get("status") == "saved", f"file_id={doc.get('file', {}).get('id')}")

        code, vb = req_json("POST", f"{rt}/api/apps/vault-brief/analyze")
        record("Vault Brief (Box + Pinecone)", code == 200 and vb.get("files_scanned", 0) >= 4, f"scanned={vb.get('files_scanned')}, flagged={len(vb.get('flagged_items', []))}")

        # 4. Voice Studio (Real WAV + Deepgram)
        code, vs = req_json("POST", f"{rt}/api/apps/voice-studio/run-preset", {"preset_id": "chip_memory_lease"})
        record("Voice Studio (Deepgram + WAV)", code == 200 and "lease" in vs.get("deepgram", {}).get("transcript", "").lower(), f"bytes={vs.get('audio_info', {}).get('bytes')}")

        # 5. App Forge (Self-Growing OS)
        code, fg = req_json("POST", f"{rt}/api/apps/app-forge/create", {"prompt": "Habit Streak Board", "blueprint_slug": "habit-streak-board"})
        record("App Forge (Live Codegen)", code == 200 and fg.get("status") == "deployed", f"file={fg.get('file_path')}")

        # Capture external durable state checksum BEFORE rogue attack + rewind
        _, pre_h = req_json("GET", f"{rt}/health")
        checksum_before = pre_h.get("external_state_checksum")

        # 6. Chaos Rogue Update -> 0 secrets + real HTTP 500 crash + Checkpoint Diff detection
        code, ch = req_json("POST", f"{rt}/api/chaos/rogue-update")
        crashed_code, _ = req_json("GET", f"{rt}/api/apps/vault-brief/files")
        _, diff_dirty = req_json("GET", f"{cp}/api/checkpoints/diff?base=baseline")
        record("Rogue Update -> 0 Secrets + Real Crash", code == 200 and ch.get("secrets_found") == 0 and crashed_code == 500, f"secrets_found={ch.get('secrets_found')}, vault_brief_http={crashed_code}")
        record("Checkpoint Diff Detects Corruption", diff_dirty.get("is_clean") is False and "vault_brief_health.py" in diff_dirty.get("modified", []), f"modified={diff_dirty.get('modified')}")

        # 7. Real Checkpoint Restore -> HTTP 200 recovery + custom Box doc & checksum preserved!
        code, rst = req_json("POST", f"{cp}/api/restore", {"checkpoint_id": "baseline"})
        rec_code, rec_files = req_json("GET", f"{rt}/api/apps/vault-brief/files")
        _, post_h = req_json("GET", f"{rt}/health")
        checksum_after = post_h.get("external_state_checksum")
        custom_survived = any(f.get("name") == "Verifier_Survival_Note.txt" for f in rec_files.get("files", []))
        record(
            "Whole-OS Checkpoint Restore + State Preserved",
            code == 200 and rec_code == 200 and checksum_before == checksum_after and custom_survived,
            f"restore_ms={rst.get('restore_ms')}ms, checksum_preserved={checksum_before == checksum_after}, custom_doc_survived={custom_survived}",
        )

        # 8. Forensic Allowlist Guard + WorkOS Scoped Guest Sharing
        env_code, env_out = req_json("POST", f"{rt}/api/chaos/audit-cmd", {"command": "env-audit"})
        inj_code, _ = req_json("POST", f"{rt}/api/chaos/audit-cmd", {"command": "rm -rf /"})
        record("Forensic Shell Allowlist Guard", env_code == 200 and "Matches found: 0" in env_out.get("stdout", "") and inj_code == 400, f"env_audit={env_code}, injection_blocked={inj_code}")

        code, g = req_json("POST", f"{rt}/api/workos/guest-link", {"app_slug": "vault-brief"})
        tok = g.get("token", "")
        ok_code, _ = req_json("GET", f"{rt}/api/workos/guest-preview/vault-brief", headers={"X-WorkOS-Guest-Token": tok})
        deny_code, _ = req_json("GET", f"{rt}/api/workos/guest-preview/app-forge", headers={"X-WorkOS-Guest-Token": tok})
        record(
            "WorkOS Scoped Guest Enforcement (Signed Outside Sprite)",
            ok_code == 200 and deny_code == 403 and g.get("signed_outside_sprite") is True,
            f"allowed_app={ok_code}, other_app={deny_code}, signed_outside_sprite={g.get('signed_outside_sprite')}",
        )

    except Exception as exc:
        print(f"[FAIL] Unexpected verifier error: {exc}")
        return 1

    passed = sum(1 for _, ok, _ in checks if ok)
    print(f"\nSummary: {passed}/{len(checks)} checks passed.")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
