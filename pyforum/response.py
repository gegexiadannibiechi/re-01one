"""HTTP response objects and the framework's HTTP error type."""

from __future__ import annotations

import json as _json
from http import HTTPStatus
from http.cookies import SimpleCookie

__all__ = [
    "HTTPError",
    "Response",
    "HTMLResponse",
    "TextResponse",
    "JSONResponse",
    "Redirect",
]


class HTTPError(Exception):
    """An error that maps directly to an HTTP status code."""

    def __init__(self, status: int = 500, message: str = None, headers=None):
        self.status = int(status)
        try:
            default = HTTPStatus(self.status).phrase
        except ValueError:
            default = "Error"
        self.message = message or default
        self.headers = dict(headers or {})
        super().__init__(f"{self.status} {self.message}")

    @property
    def code(self) -> int:
        return self.status


class Response:
    """A minimal WSGI response."""

    default_content_type = "text/html; charset=utf-8"

    def __init__(self, body="", status: int = 200, headers=None, content_type: str = None):
        if body is None:
            body = b""
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.body = body
        self.status = int(status)
        self.headers = {}
        self.cookies = []
        if content_type:
            self.headers["Content-Type"] = content_type
        self.headers.setdefault("Content-Type", self.default_content_type)
        if headers:
            self.headers.update(headers)

    # -- header helpers ---------------------------------------------------
    @property
    def status_text(self) -> str:
        try:
            return HTTPStatus(self.status).phrase
        except ValueError:
            return "Unknown"

    @property
    def content_type(self) -> str:
        return self.headers.get("Content-Type", "")

    def set_header(self, key: str, value: str) -> "Response":
        self.headers[key] = value
        return self

    def set_cookie(
        self,
        key: str,
        value: str = "",
        max_age: int = None,
        path: str = "/",
        domain: str = None,
        secure: bool = False,
        http_only: bool = True,
        same_site: str = "Lax",
    ) -> "Response":
        cookie = SimpleCookie()
        cookie[key] = value
        morsel = cookie[key]
        morsel["path"] = path
        if domain:
            morsel["domain"] = domain
        if max_age is not None:
            morsel["max-age"] = int(max_age)
            if int(max_age) == 0:
                morsel["expires"] = "Thu, 01 Jan 1970 00:00:00 GMT"
        if secure:
            morsel["secure"] = True
        if http_only:
            morsel["httponly"] = True
        if same_site:
            morsel["samesite"] = same_site
        self.cookies.append(morsel.OutputString())
        return self

    def delete_cookie(self, key: str, path: str = "/", domain: str = None) -> "Response":
        return self.set_cookie(key, "", max_age=0, path=path, domain=domain)

    # -- WSGI --------------------------------------------------------------
    def __call__(self, environ, start_response):
        body = self.body
        self.headers["Content-Length"] = str(len(body))
        header_list = list(self.headers.items())
        for cookie in self.cookies:
            header_list.append(("Set-Cookie", cookie))
        start_response(f"{self.status} {self.status_text}", header_list)
        if environ.get("REQUEST_METHOD", "GET").upper() == "HEAD":
            return [b""]
        return [body]

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.status} {len(self.body)} bytes>"


class HTMLResponse(Response):
    default_content_type = "text/html; charset=utf-8"


class TextResponse(Response):
    default_content_type = "text/plain; charset=utf-8"


class JSONResponse(Response):
    default_content_type = "application/json; charset=utf-8"

    def __init__(self, data, status: int = 200, headers=None, **dumps_kwargs):
        dumps_kwargs.setdefault("ensure_ascii", False)
        body = _json.dumps(data, **dumps_kwargs)
        super().__init__(body, status, headers, self.default_content_type)


class Redirect(Response):
    """A 302 (or custom status) redirect."""

    def __init__(self, location: str, status: int = 302, body: str = ""):
        if body == "":
            body = (
                '<!doctype html><meta charset="utf-8">'
                f'<a href="{location}">Redirecting…</a>'
            )
        super().__init__(body, status, {"Location": location}, "text/html; charset=utf-8")
