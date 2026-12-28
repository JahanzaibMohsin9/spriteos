"""SpriteOS Runtime — FastAPI entrypoint (runs inside Fly.io Sprite on :8080)."""

from __future__ import annotations

import os
import re
import time
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

SECRET_PATTERNS = re.compile(
    r"(BOX_TOKEN|PINECONE_API_KEY|DEEPGRAM_API_KEY|WORKOS_API_KEY|SPRITES_CONTROL_TOKEN|OPENAI_API_KEY|ANTHROPIC_API_KEY|GITHUB_TOKEN)",
    re.IGNORECASE,
)

STARTED_AT = time.monotonic()

app = FastAPI(
    title="SpriteOS Runtime",
    version="0.1.0",
    description="Persistent personal micro-app OS runtime living inside a Fly.io Sprite.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def audit_environment_secrets() -> list[str]:
    """Return any forbidden secret env var names found in the Sprite process."""
    return sorted(k for k in os.environ.keys() if SECRET_PATTERNS.search(k))


@app.get("/health")
async def health() -> dict:
    leaked = audit_environment_secrets()
    return {
        "status": "ok",
        "service": "spriteos-runtime",
        "mode": os.getenv("SPRITEOS_MODE", "local"),
        "sprite_name": os.getenv("SPRITE_NAME", "spriteos-personal"),
        "uptime_ms": int((time.monotonic() - STARTED_AT) * 1000),
        "secrets_in_env": len(leaked),
        "leaked_keys": leaked,
    }
