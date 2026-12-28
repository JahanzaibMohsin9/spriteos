"""Zero-Secret Fly.io Sprites Connectors Gateway Client.

CRITICAL INVARIANT:
When running inside a Fly.io Sprite (`SPRITEOS_MODE=sprite`), this client NEVER
reads any provider API key and NEVER sends an `Authorization` header. It routes
all outbound partner calls to `https://api.sprites.dev/v1/gateway/<provider>/...`
(or the base URL returned by `sprite-env connectors find <provider>`), letting
the Fly.io Sprites Gateway authenticate the Sprite cryptographically and inject
organization credentials outside the VM boundary.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import settings


@dataclass
class GatewayCallRecord:
    id: str
    timestamp: str
    provider: str
    method: str
    url: str
    auth_header_sent: str | None
    credential_injection: str
    status_code: int
    latency_ms: int
    note: str


class SpriteGatewayClient:
    """Routes Box, Pinecone, Deepgram, and WorkOS calls through Fly.io Sprites Gateway."""

    def __init__(self) -> None:
        self._base_url_cache: dict[str, str] = {}
        self._telemetry: deque[GatewayCallRecord] = deque(maxlen=60)
        self._counter = 0

    def discover_gateway_base(self, provider_slug: str) -> str:
        """Discover connector gateway base URL via `sprite-env` when inside a Sprite."""
        if provider_slug in self._base_url_cache:
            return self._base_url_cache[provider_slug]

        default_url = f"{settings.sprites_gateway_base.rstrip('/')}/{provider_slug}"
        if settings.is_sprite_mode and shutil.which("sprite-env"):
            try:
                proc = subprocess.run(
                    ["sprite-env", "connectors", "find", provider_slug],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    discovered = (
                        parsed.get("connector", {}).get("gateway_base_url")
                        or parsed.get("gateway_base_url")
                    )
                    if discovered:
                        self._base_url_cache[provider_slug] = discovered.rstrip("/")
                        return self._base_url_cache[provider_slug]
            except Exception:
                pass

        self._base_url_cache[provider_slug] = default_url
        return default_url

    def record_call(
        self,
        provider: str,
        method: str,
        path: str,
        status_code: int,
        latency_ms: int,
        note: str = "",
    ) -> GatewayCallRecord:
        self._counter += 1
        base = self.discover_gateway_base(provider)
        full_url = f"{base}/{path.lstrip('/')}"
        rec = GatewayCallRecord(
            id=f"gw_{self._counter:04d}",
            timestamp=datetime.now(timezone.utc).isoformat(),
            provider=provider,
            method=method.upper(),
            url=full_url,
            auth_header_sent=None,  # ALWAYS None inside Sprite!
            credential_injection=(
                "fly-sprites-gateway (zero-secret VM)"
                if settings.is_sprite_mode
                else "local-dev-gateway-mirror (zero-secret VM)"
            ),
            status_code=status_code,
            latency_ms=latency_ms,
            note=note,
        )
        self._telemetry.appendleft(rec)
        return rec

    async def request(
        self,
        provider: str,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        timeout: float = 20.0,
        note: str = "",
    ) -> httpx.Response:
        """Execute a live zero-secret HTTP call through the Fly.io Sprites Gateway."""
        base = self.discover_gateway_base(provider)
        url = f"{base}/{path.lstrip('/')}"

        # Enforce zero-secret invariant: strip any Authorization header if caller accidentally passed one
        safe_headers = {
            k: v
            for k, v in (headers or {}).items()
            if k.lower() != "authorization"
        }

        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(
                method=method.upper(),
                url=url,
                json=json_body,
                content=content,
                headers=safe_headers,
                params=params,
            )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        self.record_call(provider, method, path, resp.status_code, elapsed_ms, note=note)
        return resp

    def get_telemetry(self, limit: int = 25) -> list[dict[str, Any]]:
        return [asdict(r) for r in list(self._telemetry)[:limit]]

    def list_connectors_status(self) -> list[dict[str, Any]]:
        slugs = [
            ("box", settings.box_connector_slug, "Durable personal document vault (survives VM rollback)"),
            ("pinecone", settings.pinecone_connector_slug, "Shared cross-app personal semantic memory"),
            ("deepgram", settings.deepgram_connector_slug, "Voice command transcription & spoken briefs"),
            ("workos", settings.workos_connector_slug, "Scoped single-app guest sharing & audit trail"),
        ]
        return [
            {
                "partner": partner,
                "slug": slug,
                "gateway_url": self.discover_gateway_base(slug),
                "auth_header_inside_sprite": None,
                "role": role,
                "mode": "fly-sprites-gateway" if settings.is_sprite_mode else "local-mirror",
            }
            for partner, slug, role in slugs
        ]


gateway_client = SpriteGatewayClient()
