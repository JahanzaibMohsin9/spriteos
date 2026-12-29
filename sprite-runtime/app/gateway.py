"""Calls to outside services through the Sprites connector gateway.

The gateway only answers inside a Sprite and adds the credential itself, so this machine never
holds a key. `calls` lists requests that were really sent, with the status that really came back.
"""

from __future__ import annotations

import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

import httpx

GATEWAY = "http://sprite.internal/v1/gateway"
_LISTING_TTL_S = 15


class ConnectorError(RuntimeError):
    """A service could not be reached or refused the request."""


class NotConnected(ConnectorError):
    """There is no connector for this service that this Sprite may use."""


class Gateway:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(timeout=30, transport=transport)
        self._bases: dict[str, str] = {}
        self._listed_at = -_LISTING_TTL_S
        self.calls: deque[dict[str, Any]] = deque(maxlen=60)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def connected(self) -> dict[str, str]:
        """The services this Sprite can use right now, as provider -> gateway address."""
        if time.monotonic() - self._listed_at >= _LISTING_TTL_S:
            try:
                reply = await self._http.get(f"{GATEWAY}/list", timeout=8)
                reply.raise_for_status()
                listing = reply.json()["connections"]
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                raise ConnectorError(f"the connector gateway did not answer: {exc!r}") from exc
            self._bases = {
                c["provider"]: c["gateway_base_url"].rstrip("/") for c in listing
                if c.get("gateway_base_url", "").startswith(f"{GATEWAY}/")
            }
            if self._bases:  # it can be briefly empty right after a wake-up, so ask again soon
                self._listed_at = time.monotonic()
        return self._bases

    async def request(
        self, provider: str, method: str, path: str, *, purpose: str,
        ok: tuple[int, ...] = (200, 201), **kwargs: Any,
    ) -> httpx.Response:
        """Send one request. Any status outside `ok` is an error."""
        base = (await self.connected()).get(provider)
        if base is None:
            raise NotConnected(f"{provider} is not connected to this Sprite")
        started, status = time.perf_counter(), None
        try:
            reply = await self._http.request(method, base + path, **kwargs)
            status = reply.status_code
        except httpx.HTTPError as exc:
            raise ConnectorError(f"{provider} did not answer: {exc!r}") from exc
        finally:
            self.calls.appendleft({
                "at": datetime.now(UTC).isoformat(), "service": provider, "method": method,
                "path": path.split("?")[0], "purpose": purpose, "status": status,
                "ms": round((time.perf_counter() - started) * 1000),
            })
        if status not in ok:
            raise ConnectorError(f"{provider} answered {status}: {reply.text[:300]}")
        return reply
