"""One-command independent verifier for SpriteOS (Playbook Stage 2.2)."""

from __future__ import annotations

import os
import sys
import urllib.request
import json


def check_endpoint(name: str, url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        assert resp.status == 200, f"{name} returned {resp.status}"
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    runtime_url = os.getenv("SPRITE_RUNTIME_URL", "http://127.0.0.1:8080")
    cp_url = os.getenv("CONTROL_PLANE_URL", "http://127.0.0.1:8090")

    print("=== SpriteOS Judge Verifier ===")
    try:
        rt = check_endpoint("sprite-runtime /health", f"{runtime_url}/health")
        print(f"[PASS] sprite-runtime: mode={rt.get('mode')} secrets_in_env={rt.get('secrets_in_env')}")
        if rt.get("secrets_in_env", 1) != 0:
            print(f"[FAIL] Forbidden secrets present in Sprite env: {rt.get('leaked_keys')}")
            return 1

        cp = check_endpoint("control-plane /health", f"{cp_url}/health")
        print(f"[PASS] control-plane: mode={cp.get('mode')} target={cp.get('target_sprite')}")
        return 0
    except Exception as exc:
        print(f"[FAIL] Verification failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
