"""The request object handed to every view function."""

from __future__ import annotations

import json as _json
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

__all__ = ["Request", "Headers"]


class Headers:
    """Case insensitive view over the WSGI ``HTTP_*`` environment keys."""

    def __init__(self, environ):
        self._environ = environ

    @staticmethod
    def _key(name: str) -> str:
        return "HTTP_" + name.upper().replace("-", "_")

    def get(self, name, default=None):
        if name.lower() == "content-type":
            return self._environ.get("CONTENT_TYPE", default)
        if name.lower() == "content-length":
            return self._environ.get("CONTENT_LENGTH", default)
        return self._environ.get(self._key(name), default)

    def __getitem__(self, name):
        value = self.get(name)
        if value is None:
            raise KeyError(name)
        return value

    def __contains__(self, name):
        return self.get(name) is not None

    def items(self):
        for key, value in self._environ.items():
            if key.startswith("HTTP_"):
                yield key[5:].replace("_", "-").title(), value

    def to_dict(self) -> dict:
        return dict(self.items())


class Request:
    """Wraps a WSGI ``environ`` mapping.

    ``form`` and ``json`` are parsed lazily and cached, so a view is free to
    read the body multiple times.  ``multipart/form-data`` is intentionally
    not parsed: keep file uploads to a separate WSGI middleware.
    """

    def __init__(self, environ):
        self.environ = environ
        self.method = environ.get("REQUEST_METHOD", "GET").upper()
        self.path = environ.get("PATH_INFO") or "/"
        self.query_string = environ.get("QUERY_STRING", "")
        self.script_name = environ.get("SCRIPT_NAME", "")
        self.headers = Headers(environ)
        self.cookies = self._parse_cookies()
        self.args = {
            key: values[0]
            for key, values in parse_qs(self.query_string, keep_blank_values=True).items()
        }
        self._args_multi = parse_qs(self.query_string, keep_blank_values=True)
        self._raw_body = None
        self._form = None
        self._json = None
        # Filled in by the application while dispatching.
        self.session = {}
        self.user = None
        self.endpoint = None
        self.path_params = {}
        self.route = None

    # -- helpers -----------------------------------------------------------
    def _parse_cookies(self) -> dict:
        raw = self.environ.get("HTTP_COOKIE", "")
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except Exception:  # malformed cookie header
            return {}
        return {key: morsel.value for key, morsel in jar.items()}

    @property
    def content_type(self) -> str:
        return self.environ.get("CONTENT_TYPE", "")

    @property
    def content_length(self) -> int:
        try:
            return int(self.environ.get("CONTENT_LENGTH") or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def body(self) -> bytes:
        if self._raw_body is None:
            stream = self.environ.get("wsgi.input")
            length = self.content_length
            self._raw_body = stream.read(length) if (stream is not None and length) else b""
        return self._raw_body

    @property
    def form(self) -> dict:
        if self._form is None:
            self._form = {}
            ctype = self.content_type.lower()
            if "application/x-www-form-urlencoded" in ctype:
                parsed = parse_qs(self.body.decode("utf-8", "replace"), keep_blank_values=True)
                self._form = {key: values[0] for key, values in parsed.items()}
                self._form_multi = parsed
            else:
                self._form_multi = {}
        return self._form

    @property
    def form_multi(self) -> dict:
        _ = self.form
        return getattr(self, "_form_multi", {})

    def getlist(self, name):
        self.form
        return list(getattr(self, "_form_multi", {}).get(name, []))

    @property
    def json(self):
        if self._json is None:
            if "application/json" in self.content_type.lower() and self.body:
                try:
                    self._json = _json.loads(self.body.decode("utf-8", "replace"))
                except ValueError:
                    self._json = None
            else:
                self._json = None
        return self._json

    def value(self, key, default=None):
        """Look in the form first, then in the query string."""
        if key in self.form:
            return self.form[key]
        return self.args.get(key, default)

    # -- URL helpers -------------------------------------------------------
    @property
    def host(self) -> str:
        return self.environ.get("HTTP_HOST") or self.environ.get("SERVER_NAME", "localhost")

    @property
    def scheme(self) -> str:
        return self.environ.get("wsgi.url_scheme", "http")

    @property
    def base_url(self) -> str:
        return f"{self.scheme}://{self.host}{self.script_name}"

    @property
    def url(self) -> str:
        url = self.base_url.rstrip("/") + self.path
        if self.query_string:
            url += "?" + self.query_string
        return url

    @property
    def remote_addr(self) -> str:
        return self.environ.get("REMOTE_ADDR", "")

    @property
    def user_agent(self) -> str:
        return self.environ.get("HTTP_USER_AGENT", "")

    @property
    def referer(self) -> str:
        return self.environ.get("HTTP_REFERER", "")

    @property
    def is_xhr(self) -> bool:
        return self.headers.get("X-Requested-With", "").lower() == "xmlhttprequest"

    def is_secure(self) -> bool:
        return self.scheme == "https"

    def __repr__(self) -> str:
        return f"<Request {self.method} {self.path}>"
