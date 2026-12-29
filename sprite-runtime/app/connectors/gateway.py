"""Zero-Secret Fly.io Sprites Connectors Gateway Client.

CRITICAL INVARIANT:
When running inside a Fly.io Sprite (`SPRITEOS_MODE=sprite`), this client NEVER
reads any provider API key and NEVER sends an `Authorization` header. It discovers
live org-connected connectors dynamically via `sprite-env connectors list --json`
(refreshing every 15s so newly connected dashboard connectors activate without
redeploying!), and routes outbound calls through each connector's exact
`gateway_base_url` with zero credentials inside the VM.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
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
        self._live_connections: dict[str, str] = {}
        self._last_refresh_at: float = 0.0
        self._telemetry: deque[GatewayCallRecord] = deque(maxlen=60)
        self._counter = 0

    def _find_sprite_env(self) -> str | None:
        found = shutil.which("sprite-env")
        if found:
            return found
        for candidate in ("/.sprite/bin/sprite-env", "/usr/local/bin/sprite-env"):
            if Path(candidate).exists():
                return candidate
        return None

    def _refresh_live_connections(self) -> dict[str, str]:
        """Refresh active connector gateway_base_url map via sprite.internal (15s TTL when populated)."""
        now = time.monotonic()
        if self._live_connections and (now - self._last_refresh_at < 15.0):
            return self._live_connections
        if not settings.is_sprite_mode:
            return self._live_connections

        data: dict[str, Any] | None = None
        # Primary: direct zero-overhead HTTP call to Fly's internal gateway list endpoint
        try:
            r = httpx.get("http://sprite.internal/v1/gateway/list", timeout=2.5)
            if r.status_code == 200:
                data = r.json()
        except Exception:
            data = None

        # Fallback: sprite-env connectors list (no --json flag; always prints JSON)
        if data is None:
            sprite_env_bin = self._find_sprite_env()
            if sprite_env_bin:
                try:
                    proc = subprocess.run(
                        [sprite_env_bin, "connectors", "list"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                        check=False,
                    )
                    if proc.returncode == 0 and proc.stdout.strip():
                        data = json.loads(proc.stdout)
                except Exception:
                    pass

        if data:
            found: dict[str, str] = {}
            for conn in data.get("connections", []):
                prov = str(conn.get("provider", "")).lower()
                url = str(conn.get("gateway_base_url", "")).rstrip("/")
                if prov and url:
                    found[prov] = url
            if found:
                self._live_connections = found
                self._last_refresh_at = now
        return self._live_connections

    def has_live_connection(self, provider_slug: str) -> bool:
        if not settings.is_sprite_mode:
            return False
        conns = self._refresh_live_connections()
        return provider_slug.lower() in conns

    def discover_gateway_base(self, provider_slug: str) -> str:
        conns = self._refresh_live_connections()
        if provider_slug.lower() in conns:
            return conns[provider_slug.lower()]
        return f"{settings.sprites_gateway_base.rstrip('/')}/{provider_slug}"

    def record_call(
        self,
        provider: str,
        method: str,
        path: str,
        status_code: int,
        latency_ms: int,
        note: str = "",
        live_gateway: bool = False,
    ) -> GatewayCallRecord:
        self._counter += 1
        base = self.discover_gateway_base(provider)
        full_url = f"{base}/{path.lstrip('/')}"
        if live_gateway:
            inj = "fly-sprites-gateway (live zero-secret VM)"
        elif settings.is_sprite_mode:
            inj = "sprite-vault-ready (connect provider in Fly dashboard)"
        else:
            inj = "local-dev-gateway-mirror (zero-secret VM)"
        rec = GatewayCallRecord(
            id=f"gw_{self._counter:04d}",
            timestamp=datetime.now(timezone.utc).isoformat(),
            provider=provider,
            method=method.upper(),
            url=full_url,
            auth_header_sent=None,  # ALWAYS None inside Sprite!
            credential_injection=inj,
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

        # Enforce zero-secret invariant: strip any Authorization header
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
        self.record_call(
            provider, method, path, resp.status_code, elapsed_ms, note=note, live_gateway=True
        )
        return resp

    def get_telemetry(self, limit: int = 25) -> list[dict[str, Any]]:
        return [asdict(r) for r in list(self._telemetry)[:limit]]

    def list_connectors_status(self) -> list[dict[str, Any]]:
        conns = self._refresh_live_connections()
        slugs = [
            ("box", settings.box_connector_slug, "Durable personal document vault (survives VM rollback)"),
            ("pinecone", settings.pinecone_connector_slug, "Shared cross-app personal semantic memory"),
            ("github", "github", "Live developer identity & repository context"),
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
                "connected_live": slug.lower() in conns,
                "mode": (
                    "fly-sprites-gateway (live)"
                    if slug.lower() in conns
                    else ("sprite-ready (connect in Fly dashboard)" if settings.is_sprite_mode else "local-mirror")
                ),
            }
            for partner, slug, role in slugs
        ]


gateway_client = SpriteGatewayClient()
