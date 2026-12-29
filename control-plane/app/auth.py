"""Who is asking, and proof to the runtime that this control plane asked."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SESSION_S = 7 * 24 * 3600
COOKIE = "spriteos_owner"


def _kept(path: Path, make) -> bytes:
    """Read a key, creating it on first use with owner-only access."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_bytes(make())
    return path.read_bytes()


class Signer:
    """The private half stays here. The Sprite only ever sees `public`."""

    def __init__(self, folder: Path) -> None:
        raw = _kept(folder / "signing.key", lambda: Ed25519PrivateKey.generate().private_bytes_raw())
        self._key = Ed25519PrivateKey.from_private_bytes(raw)
        self.public = base64.b64encode(self._key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()

    def header(self, method: str, path: str, body: bytes, role: str) -> str:
        claims = json.dumps({
            "method": method, "path": path, "body": hashlib.sha256(body).hexdigest(),
            "role": role, "at": time.time(),
        }).encode()
        return ".".join(base64.b64encode(b).decode() for b in (claims, self._key.sign(claims)))


def hash_key(key: str, salt: bytes) -> str:
    return f"{salt.hex()}.{hashlib.scrypt(key.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


class Sessions:
    def __init__(self, folder: Path, owner_key: str = "") -> None:
        self._secret = _kept(folder / "session.key", lambda: secrets.token_bytes(32))
        self._file = folder / "owner.hash"
        self._from_env = hash_key(owner_key, b"from-environment") if owner_key else ""

    def _known(self) -> str:
        """Read each time, so a newly set key works without a restart."""
        return self._file.read_text().strip() if self._file.exists() else self._from_env

    @property
    def enabled(self) -> bool:
        return bool(self._known())

    def set_key(self, key: str) -> None:
        self._file.touch(mode=0o600)
        self._file.write_text(hash_key(key, secrets.token_bytes(16)))

    def _sign(self, expires: str) -> str:
        # Bound to the owner key, so changing the key signs everyone out.
        return hmac.new(self._secret, f"{expires}.{self._known()}".encode(), hashlib.sha256).hexdigest()

    def open(self, key: str) -> str | None:
        """A session cookie if the key is right."""
        known = self._known()
        if not known or not hmac.compare_digest(
                hash_key(key, bytes.fromhex(known.split(".")[0])), known):
            return None
        expires = str(int(time.time() + SESSION_S))
        return f"{expires}.{self._sign(expires)}"

    def valid(self, cookie: str) -> bool:
        expires, _, signature = cookie.partition(".")
        return self.enabled and expires.isdigit() and int(expires) > time.time() \
            and hmac.compare_digest(signature.encode(), self._sign(expires).encode())


class Limiter:
    """At most `count` events per `per_s` seconds for each key."""

    def __init__(self, count: int, per_s: float) -> None:
        self._count, self._per_s = count, per_s
        self._seen: dict[str, deque[float]] = defaultdict(deque)

    def full(self, key: str = "") -> bool:
        """Whether one more would be too many. Looking does not count."""
        now = time.monotonic()
        return sum(now - then <= self._per_s for then in self._seen.get(key, ())) >= self._count

    def allow(self, key: str = "") -> bool:
        now = time.monotonic()
        if len(self._seen) > 5000:
            self._seen.clear()
        seen = self._seen[key]
        while seen and now - seen[0] > self._per_s:
            seen.popleft()
        if len(seen) >= self._count:
            return False
        seen.append(now)
        return True
