"""Calls to outside services through the Sprites connector gateway.

The gateway only answers inside a Sprite and adds the credential itself, so this machine never
holds a key. `calls` lists requests that were really sent, with the status that really came back.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

import httpx

log = logging.getLogger(__name__)
GATEWAY = "http://sprite.internal/v1/gateway"
_LISTING_TTL_S = 15
_PASSING = (500, 502, 503, 504)
_RETRY_AFTER_S = 0.4
# Seen live: right after a Sprite is restored, the first request can hang for 15 seconds and then
# answer or fail, while a normal one takes under a second. So the first try is given up early.
_FIRST_TRY_S = 3


class ConnectorError(RuntimeError):
    """A service could not be reached or refused the request."""


class NotConnected(ConnectorError):
    """There is no connector for this service that this Sprite may use."""


class Gateway:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            # A connection from before a sleep or a restore is dead, and the first request on it
            # hangs for 15 seconds. So none is kept.
            timeout=30, limits=httpx.Limits(max_keepalive_connections=0), transport=transport)
        self._bases: dict[str, str] = {}
        self._listed_at = -_LISTING_TTL_S
        self.calls: deque[dict[str, Any]] = deque(maxlen=60)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def connected(self) -> dict[str, str]:
        """The services this Sprite can use right now, as provider -> gateway address."""
        if time.monotonic() - self._listed_at >= _LISTING_TTL_S:
            for attempt in (1, 2):
                try:
                    reply = await self._http.get(f"{GATEWAY}/list", timeout=_FIRST_TRY_S)
                    reply.raise_for_status()
                    listing = reply.json()["connections"]
                    break
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    if attempt == 2:
                        raise self._silent("the connector gateway", exc) from exc
                    await asyncio.sleep(_RETRY_AFTER_S)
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
        """Send one request. Any status outside `ok` is an error.

        A passing failure is tried once more, but only where doing it twice changes nothing:
        reads, and everything sent to Pinecone. A Box upload is never repeated.
        """
        repeatable = method == "GET" or provider == "pinecone"
        first = {"timeout": _FIRST_TRY_S} if repeatable else {}
        try:
            reply = await self._send(provider, method, path, purpose, **first, **kwargs)
            if not (repeatable and reply.status_code in _PASSING):
                return self._checked(provider, reply, ok)
        except httpx.HTTPError as exc:
            if not repeatable:
                raise self._silent(provider, exc) from exc
        await asyncio.sleep(_RETRY_AFTER_S)
        try:
            reply = await self._send(provider, method, path, purpose, **kwargs)
        except httpx.HTTPError as exc:
            raise self._silent(provider, exc) from exc
        return self._checked(provider, reply, ok)

    # What a service says about an error can hold anything, so it goes to the log, not the page.

    @staticmethod
    def _silent(who: str, exc: Exception) -> ConnectorError:
        log.warning("%s did not answer: %r", who, exc)
        return ConnectorError(f"{who[0].upper()}{who[1:]} did not answer.")

    @staticmethod
    def _checked(provider: str, reply: httpx.Response, ok: tuple[int, ...]) -> httpx.Response:
        if reply.status_code not in ok:
            log.warning("%s answered %s: %s", provider, reply.status_code, reply.text[:300])
            raise ConnectorError(f"{provider.capitalize()} answered {reply.status_code}.")
        return reply

    async def _send(
        self, provider: str, method: str, path: str, purpose: str, **kwargs: Any,
    ) -> httpx.Response:
        """One real request, and one entry in `calls`."""
        base = (await self.connected()).get(provider)
        if base is None:
            raise NotConnected(f"{provider} is not connected to this Sprite")
        started, status = time.perf_counter(), None
        try:
            reply = await self._http.request(method, base + path, **kwargs)
            status = reply.status_code
            return reply
        finally:
            self.calls.appendleft({
                "at": datetime.now(UTC).isoformat(), "service": provider, "method": method,
                "path": path.split("?")[0], "purpose": purpose, "status": status,
                "ms": round((time.perf_counter() - started) * 1000),
            })
