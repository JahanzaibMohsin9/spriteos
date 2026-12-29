import base64
import hashlib
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import auth, home, main
from app.config import settings

KEY = Ed25519PrivateKey.generate()


def signed(method, path, body=b"", role="owner", at=None, key=KEY):
    claims = json.dumps({"method": method, "path": path, "role": role, "at": at or time.time(),
                         "body": hashlib.sha256(body).hexdigest()}).encode()
    parts = (base64.b64encode(p).decode() for p in (claims, key.sign(claims)))
    return {"X-SpriteOS-Auth": ".".join(parts)}


class Client:
    def __init__(self, http):
        self.http = http

    async def __call__(self, method, path, body=None, role="owner"):
        raw = json.dumps(body).encode() if body is not None else b""
        headers = signed(method, path, raw, role) | {"Content-Type": "application/json"}
        return await self.http.request(method, path, content=raw, headers=headers)


@pytest.fixture
def computer(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "home", tmp_path / "home")
    monkeypatch.setattr(settings, "local_store", tmp_path / "outside")
    monkeypatch.setattr(auth, "_key", KEY.public_key())
    home.prepare()
    monkeypatch.setattr(main, "runtime", main.Runtime())
    return tmp_path


@pytest.fixture
async def call(computer):
    transport = httpx.ASGITransport(main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://sprite") as http:
        yield Client(http)
