"""Password hashing, CSRF protection and random tokens.

Passwords use PBKDF2-HMAC-SHA256 from :mod:`hashlib` so no third party
crypto package is required.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

__all__ = [
    "hash_password",
    "check_password",
    "generate_token",
    "constant_time_compare",
    "csrf_token",
    "check_csrf",
    "safe_next_url",
]

_ALGORITHM = "sha256"
_ITERATIONS = 120_000
_PREFIX = f"pbkdf2_{_ALGORITHM}"
CSRF_SESSION_KEY = "_csrf"


def hash_password(password: str, iterations: int = _ITERATIONS) -> str:
    """Return ``pbkdf2_sha256$iterations$salt$hexdigest``."""
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        _ALGORITHM, password.encode("utf-8"), salt.encode("ascii"), int(iterations)
    ).hex()
    return f"{_PREFIX}${int(iterations)}${salt}${digest}"


def check_password(password: str, stored: str) -> bool:
    """Verify ``password`` against a hash produced by :func:`hash_password`."""
    if not password or not stored or not isinstance(stored, str):
        return False
    try:
        prefix, iterations, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if prefix != _PREFIX:
        return False
    try:
        iterations = int(iterations)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac(
        _ALGORITHM, password.encode("utf-8"), salt.encode("ascii"), iterations
    ).hex()
    return hmac.compare_digest(candidate, digest)


def generate_token(length: int = 32) -> str:
    """URL safe random token, useful for CSRF and API keys."""
    return secrets.token_urlsafe(length)


def constant_time_compare(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return hmac.compare_digest(str(left), str(right))


def csrf_token(session) -> str:
    """Return the CSRF token of ``session``, creating it on demand."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def check_csrf(session, token) -> bool:
    expected = session.get(CSRF_SESSION_KEY)
    if not expected or not token:
        return False
    return hmac.compare_digest(str(expected), str(token))


def safe_next_url(target, fallback: str = "/"):
    """Only allow local redirect targets (prevents open redirects)."""
    if not target or not isinstance(target, str):
        return fallback
    if not target.startswith("/") or target.startswith("//"):
        return fallback
    if "\\" in target or "\r" in target or "\n" in target:
        return fallback
    return target
