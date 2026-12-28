"""SpriteOS Control Plane — Out-of-band Fly.io Sprites Checkpoint & Restore API (:8090)."""

from __future__ import annotations

import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="SpriteOS Control Plane",
    version="0.1.0",
    description="Out-of-band Fly.io Sprites checkpoint & ~300ms restore orchestrator.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "service": "spriteos-control-plane",
        "mode": os.getenv("SPRITEOS_MODE", "local"),
        "target_sprite": os.getenv("SPRITE_NAME", "spriteos-personal"),
        "sprites_api_version": os.getenv("SPRITES_API_VERSION", "2026-12-01"),
    }
