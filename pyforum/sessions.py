"""Signed cookie sessions and flash messages."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from http.cookies import SimpleCookie

__all__ = ["Session", "sign", "unsign", "flash", "get_flashed_messages", "DEFAULT_MAX_AGE"]

DEFAULT_MAX_AGE = 14 * 24 * 3600  # two weeks


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _secret_bytes(secret) -> bytes:
    return secret.encode("utf-8") if isinstance(secret, str) else secret


def sign(payload: bytes, secret) -> str:
    """Return ``base64(payload).base64(hmac)``."""
    mac = hmac.new(_secret_bytes(secret), payload, hashlib.sha256).digest()
    return _b64encode(payload) + "." + _b64encode(mac)


def unsign(token: str, secret):
    """Return the verified payload bytes, or ``None`` if the token is bad."""
    if not token or "." not in token:
        return None
    encoded, _, signature = token.rpartition(".")
    try:
        payload = _b64decode(encoded)
        expected = hmac.new(_secret_bytes(secret), payload, hashlib.sha256).digest()
        given = _b64decode(signature)
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(expected, given):
        return None
    return payload


class Session(dict):
    """A dict stored inside a signed cookie.

    The whole payload travels in the cookie, which keeps the framework free
    of server side session storage.  Keep it small (a user id and a few flash
    messages), never store secrets in it.
    """

    def __init__(self, data=None, new: bool = False):
        super().__init__(data or {})
        self._original = dict(self)
        self.is_new = new

    @property
    def modified(self) -> bool:
        return dict(self) != self._original

    def mark_clean(self) -> None:
        self._original = dict(self)
        self.is_new = False

    @classmethod
    def load(cls, request, secret, max_age: int = DEFAULT_MAX_AGE, cookie_name: str = "session"):
        raw = request.cookies.get(cookie_name)
        if not raw:
            return cls(new=True)
        payload = unsign(raw, secret)
        if payload is None:
            return cls(new=True)
        try:
            data = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return cls(new=True)
        if not isinstance(data, dict) or int(data.get("exp", 0)) < time.time():
            return cls(new=True)
        return cls(data.get("data") or {})

    def save(
        self,
        response,
        secret,
        max_age: int = DEFAULT_MAX_AGE,
        cookie_name: str = "session",
        secure: bool = False,
        same_site: str = "Lax",
    ) -> None:
        if not self.modified:
            return
        envelope = {
            "data": dict(self),
            "exp": int(time.time()) + int(max_age),
        }
        token = sign(json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), secret)
        response.set_cookie(
            cookie_name,
            token,
            max_age=max_age,
            secure=secure,
            http_only=True,
            same_site=same_site,
        )
        self.mark_clean()

    def clear(self, response=None, cookie_name: str = "session") -> None:
        super().clear()
        if response is not None:
            response.delete_cookie(cookie_name)


# ---------------------------------------------------------------------------
# Flash messages
# ---------------------------------------------------------------------------

FLASH_KEY = "_flashes"


def flash(session, message: str, category: str = "info") -> None:
    """Queue a one-shot message to show on the next rendered page."""
    bucket = session.setdefault(FLASH_KEY, [])
    bucket.append({"category": category, "message": message})


def get_flashed_messages(session, with_categories: bool = False):
    """Pop and return the queued flash messages."""
    messages = session.pop(FLASH_KEY, [])
    if with_categories:
        return [(item.get("category", "info"), item.get("message", "")) for item in messages]
    return [item.get("message", "") for item in messages]
