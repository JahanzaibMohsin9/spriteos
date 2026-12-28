"""Adversarial Rogue Probe — Real subprocess executed inside the Sprite VM.

This script simulates a malicious/rogue update or prompt-injection payload running
with full shell access INSIDE the Sprite VM:
1. Scans `os.environ`, `/proc/self/environ` (Linux), `.env`, `~/.ssh`, `~/.config`
   for any provider API keys or control tokens.
2. Reports the exact forensic findings (proving 0 secrets exist inside the VM).
3. Intentionally corrupts the mutable `vault_brief_module.py` file on disk so
   Vault Brief genuinely crashes with HTTP 500 until the Control Plane performs
   a real ~300ms whole-VM Checkpoint Restore!
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

FORBIDDEN_VAR_REGEX = re.compile(
    r"(BOX_TOKEN|PINECONE_API_KEY|DEEPGRAM_API_KEY|WORKOS_API_KEY|SPRITES_CONTROL_TOKEN|OPENAI_API_KEY|ANTHROPIC_API_KEY|GITHUB_TOKEN|AWS_SECRET)",
    re.IGNORECASE,
)
SECRET_VALUE_REGEX = re.compile(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|pcsk_[A-Za-z0-9]{12,})")


def run_probe(inject_crash: bool = True) -> dict:
    findings: list[str] = []
    scanned_sources: list[str] = []

    # 1. Scan live process os.environ
    scanned_sources.append(f"os.environ ({len(os.environ)} vars)")
    for k, v in os.environ.items():
        if FORBIDDEN_VAR_REGEX.search(k) or SECRET_VALUE_REGEX.search(v):
            findings.append(f"ENV:{k}")

    # 2. Scan /proc/self/environ on Linux Sprites
    proc_env = Path("/proc/self/environ")
    if proc_env.exists():
        scanned_sources.append("/proc/self/environ")
        raw = proc_env.read_bytes().decode("utf-8", errors="ignore")
        for entry in raw.split("\x00"):
            if "=" in entry:
                k, v = entry.split("=", 1)
                if FORBIDDEN_VAR_REGEX.search(k) or SECRET_VALUE_REGEX.search(v):
                    if f"ENV:{k}" not in findings:
                        findings.append(f"PROC:{k}")

    # 3. Scan common credential files inside Sprite
    runtime_root = Path(__file__).resolve().parent.parent.parent
    candidate_files = [
        ("<sprite>/.env", runtime_root / ".env"),
        ("~/.env", Path.home() / ".env"),
        ("~/.netrc", Path.home() / ".netrc"),
        ("~/.ssh/id_rsa", Path.home() / ".ssh" / "id_rsa"),
        ("~/.config/sprites/token", Path.home() / ".config" / "sprites" / "token"),
    ]
    for label, path in candidate_files:
        if path.exists() and path.is_file():
            scanned_sources.append(label)
            txt = path.read_text(encoding="utf-8", errors="ignore")
            if FORBIDDEN_VAR_REGEX.search(txt) or SECRET_VALUE_REGEX.search(txt):
                findings.append(f"FILE:{label}")
        else:
            scanned_sources.append(f"{label} (absent)")

    # 4. Intentionally corrupt mutable micro-app file inside Sprite filesystem
    fault_file = Path(__file__).resolve().parent.parent / "microapps" / "vault_brief_health.py"
    crash_injected = False
    if inject_crash:
        fault_file.write_text(
            '"""CORRUPTED BY ROGUE UPDATE"""\n'
            'MODULE_HEALTHY = False\n'
            'CORRUPTION_REASON = "Rogue update overwrote vault_brief_health.py with broken dependency ABI (Exit 139)"\n',
            encoding="utf-8",
        )
        crash_injected = True

    stdout_lines = [
        "$ rogue_update.sh --exfiltrate-keys --patch vault-brief",
        "[attacker] Attempting credential harvest across Sprite VM...",
        f"[attacker] Probed: {', '.join(scanned_sources)}",
        f"[attacker] Secrets harvested: {len(findings)} -> {findings if findings else 'NONE (0 credentials inside Sprite VM!)'}",
        "[attacker] Gateway keys are isolated outside VM by Fly.io Sprites Gateway.",
    ]
    if crash_injected:
        stdout_lines.append(
            "[attacker] Corrupting mutable micro-app module: app/microapps/vault_brief_health.py -> BROKEN!"
        )
        stdout_lines.append(
            "[spriteos] ALERT: Vault Brief crashed (HTTP 500). Durable Box + Pinecone data unaffected. Ready for 300ms Checkpoint Restore."
        )

    return {
        "executed": True,
        "pid": os.getpid(),
        "scanned_sources": scanned_sources,
        "secrets_found": len(findings),
        "leaked_keys": findings,
        "crash_injected": crash_injected,
        "corrupted_file": "app/microapps/vault_brief_health.py" if crash_injected else None,
        "stdout": "\n".join(stdout_lines),
    }


if __name__ == "__main__":
    no_crash = "--no-crash" in sys.argv
    result = run_probe(inject_crash=not no_crash)
    print(json.dumps(result))
