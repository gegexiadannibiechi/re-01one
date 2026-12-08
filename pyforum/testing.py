"""A WSGI test client, used by the test-suite and handy for smoke tests."""

from __future__ import annotations

import io
import json as _json
import sys
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit

__all__ = ["Client", "TestResponse"]


class TestResponse:
    def __init__(self, status: str, headers, body: bytes):
        self.status = status
        self.status_code = int(status.split(" ", 1)[0])
        self.headers = list(headers)
        self.header_map = {}
        for key, value in headers:
            self.header_map.setdefault(key.lower(), []).append(value)
        self.data = body
        self.text = body.decode("utf-8", "replace")
        self.cookies = {}
        for raw in self.header_map.get("set-cookie", []):
            jar = SimpleCookie()
            try:
                jar.load(raw)
            except Exception:
                continue
            for key, morsel in jar.items():
                self.cookies[key] = morsel.value

    def json(self):
        return _json.loads(self.text)

    def header(self, name: str, default=None):
        values = self.header_map.get(name.lower())
        return values[-1] if values else default

    def __repr__(self) -> str:
        return f"<TestResponse {self.status}>"


class Client:
    """Minimal client that speaks WSGI directly, keeping cookies between calls."""

    def __init__(self, app):
        self.app = app
        self.cookies = {}
        self.default_headers = {
            "Host": "localhost",
            "User-Agent": "pyforum-testclient/1.0",
            "Accept": "*/*",
        }

    def open(
        self,
        path: str,
        method: str = "GET",
        data=None,
        json=None,
        headers=None,
    ) -> TestResponse:
        parts = urlsplit(path)
        body = b""
        content_type = ""
        if json is not None:
            body = _json.dumps(json).encode("utf-8")
            content_type = "application/json"
        elif data is not None:
            body = urlencode(data, doseq=True).encode("utf-8")
            content_type = "application/x-www-form-urlencoded"

        environ = {
            "REQUEST_METHOD": method.upper(),
            "PATH_INFO": parts.path or "/",
            "QUERY_STRING": parts.query,
            "SCRIPT_NAME": "",
            "SERVER_NAME": "localhost",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": sys.stderr,
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
            "CONTENT_LENGTH": str(len(body)),
        }
        if content_type:
            environ["CONTENT_TYPE"] = content_type
        merged = dict(self.default_headers)
        merged.update(headers or {})
        for key, value in merged.items():
            environ["HTTP_" + key.upper().replace("-", "_")] = value
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join(f"{key}={value}" for key, value in self.cookies.items())

        captured = {}

        def start_response(status, response_headers, exc_info=None):
            captured["status"] = status
            captured["headers"] = response_headers

        chunks = self.app(environ, start_response)
        try:
            body_out = b"".join(chunks)
        finally:
            close = getattr(chunks, "close", None)
            if close is not None:
                close()

        response = TestResponse(captured["status"], captured["headers"], body_out)
        self.cookies.update(response.cookies)
        return response

    def get(self, path: str, **kwargs) -> TestResponse:
        return self.open(path, "GET", **kwargs)

    def post(self, path: str, **kwargs) -> TestResponse:
        return self.open(path, "POST", **kwargs)

    def put(self, path: str, **kwargs) -> TestResponse:
        return self.open(path, "PUT", **kwargs)

    def delete(self, path: str, **kwargs) -> TestResponse:
        return self.open(path, "DELETE", **kwargs)
