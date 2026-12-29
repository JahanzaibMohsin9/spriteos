"""Only the control plane may use this API, and it proves itself with a signature.

This machine holds the public key only. Code running here can check a request but never make one,
so taking over the Sprite does not give anyone the owner's powers.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import HTTPException, Request

from .config import settings

MAX_AGE_S = 60
_key: Ed25519PublicKey | None = None


async def _public_key() -> Ed25519PublicKey:
    global _key
    if _key is None:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                reply = await client.get(f"{settings.control_plane_url}/api/public-key")
                reply.raise_for_status()
            _key = Ed25519PublicKey.from_public_bytes(base64.b64decode(reply.json()["ed25519"]))
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise HTTPException(503, "cannot reach the control plane to check requests") from exc
    return _key


async def caller(request: Request) -> str:
    """The verified role behind this request: "owner" or "visitor"."""
    try:
        claims, signature = request.headers.get("x-spriteos-auth", "").split(".")
        raw = base64.b64decode(claims, validate=True)
        (await _public_key()).verify(base64.b64decode(signature, validate=True), raw)
        said = json.loads(raw)
    except (ValueError, InvalidSignature) as exc:
        raise HTTPException(401, "this address only answers its control plane") from exc
    expected = {
        "method": request.method, "path": request.url.path,
        "body": hashlib.sha256(await request.body()).hexdigest(),
    }
    if any(said.get(k) != v for k, v in expected.items()) \
            or abs(time.time() - said.get("at", 0)) > MAX_AGE_S \
            or said.get("role") not in ("owner", "visitor"):
        raise HTTPException(401, "this signature is for a different request")
    return said["role"]


async def owner(request: Request) -> str:
    role = await caller(request)
    if role != "owner":
        raise HTTPException(403, "only the owner can do this")
    return role
