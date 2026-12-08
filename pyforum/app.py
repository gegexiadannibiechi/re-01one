"""The application object: routing, sessions, CSRF, static files and errors."""

from __future__ import annotations

import mimetypes
import os
import secrets
import traceback

from .request import Request
from .response import HTTPError, HTMLResponse, JSONResponse, Response, TextResponse
from .routing import Router
from .security import check_csrf, csrf_token
from .sessions import DEFAULT_MAX_AGE, Session
from .templates import TemplateError, TemplateLoader
from .utils import Markup, escape

__all__ = ["App"]

_PROTECTED_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class _CsrfInput(Markup):
    """The pre-rendered CSRF hidden field.

    Templates may either print it directly (``{{ csrf_input }}``) or call it
    (``{{ csrf_input() }}``); both forms produce the same markup.
    """

    __slots__ = ()

    def __call__(self):
        return self



class App:
    """A small WSGI application.

    Typical use::

        app = App(secret_key="change-me", template_folder="templates")

        @app.get("/")
        def index(request):
            return app.render(request, "index.html", title="Hello")

        app.run(port=8000)
    """

    def __init__(
        self,
        secret_key=None,
        template_folder=None,
        static_folder=None,
        static_url_path: str = "/static",
        debug: bool = False,
        auto_reload=None,
        session_cookie: str = "session",
        session_max_age: int = DEFAULT_MAX_AGE,
    ):
        self.secret_key = secret_key or secrets.token_hex(32)
        self.debug = bool(debug)
        self.session_cookie = session_cookie
        self.session_max_age = int(session_max_age)
        self.static_url_path = "/" + static_url_path.strip("/")
        self.static_folder = os.path.abspath(static_folder) if static_folder else None
        self.router = Router()
        self.templates = TemplateLoader(
            template_folder,
            auto_reload=self.debug if auto_reload is None else bool(auto_reload),
        )
        self.before_request_funcs = []
        self.after_request_funcs = []
        self.context_processors = []
        self.error_handlers = {}
        self.template_globals = {}
        self.csrf_enabled = False
        self.config = {}

    # ------------------------------------------------------------------
    # Routing helpers
    # ------------------------------------------------------------------
    def add_url_rule(self, rule: str, func, methods=("GET",), endpoint: str = None):
        return self.router.add(rule, func, endpoint=endpoint, methods=methods)

    def route(self, rule: str, methods=("GET",), endpoint: str = None):
        def decorator(func):
            self.add_url_rule(rule, func, methods=methods, endpoint=endpoint or func.__name__)
            return func

        return decorator

    def get(self, rule: str, endpoint: str = None):
        return self.route(rule, ("GET",), endpoint)

    def post(self, rule: str, endpoint: str = None):
        return self.route(rule, ("POST",), endpoint)

    def put(self, rule: str, endpoint: str = None):
        return self.route(rule, ("PUT",), endpoint)

    def patch(self, rule: str, endpoint: str = None):
        return self.route(rule, ("PATCH",), endpoint)

    def delete(self, rule: str, endpoint: str = None):
        return self.route(rule, ("DELETE",), endpoint)

    def url_for(self, endpoint: str, **values) -> str:
        return self.router.url_for(endpoint, **values)

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------
    def before_request(self, func):
        self.before_request_funcs.append(func)
        return func

    def after_request(self, func):
        self.after_request_funcs.append(func)
        return func

    def context_processor(self, func):
        self.context_processors.append(func)
        return func

    def errorhandler(self, status):
        def decorator(func):
            self.error_handlers[int(status)] = func
            return func

        return decorator

    def enable_csrf(self, enabled: bool = True) -> "App":
        self.csrf_enabled = bool(enabled)
        return self

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def render(self, request, template_name: str, status: int = 200, headers=None, **context):
        """Render ``template_name`` and return an :class:`HTMLResponse`."""
        session = getattr(request, "session", {})
        context.setdefault("request", request)
        context.setdefault("url_for", self.url_for)
        context.setdefault("csrf_token", lambda: csrf_token(session))
        if "csrf_input" not in context:
            context["csrf_input"] = _CsrfInput(
                '<input type="hidden" name="_csrf" value="'
                + str(escape(csrf_token(session)))
                + '">'
            )
        context.setdefault("debug", self.debug)
        for key, value in self.template_globals.items():
            context.setdefault(key, value)
        for processor in self.context_processors:
            extra = processor(request) or {}
            for key, value in extra.items():
                # Values a view passed explicitly win over globally injected
                # ones; processors only fill in what the view left out.
                context.setdefault(key, value)
        html = self.templates.render(template_name, context)
        return HTMLResponse(html, status, headers)

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------
    def make_response(self, result) -> Response:
        if isinstance(result, Response):
            return result
        if result is None:
            return Response("", 204, content_type="text/plain; charset=utf-8")
        if isinstance(result, (dict, list)):
            return JSONResponse(result)
        if isinstance(result, tuple):
            if not result:
                raise TypeError("an empty tuple is not a valid response")
            body = result[0]
            status = result[1] if len(result) > 1 else 200
            headers = result[2] if len(result) > 2 else None
            response = self.make_response(body)
            response.status = int(status)
            if headers:
                response.headers.update(headers)
            return response
        if isinstance(result, bytes):
            return Response(result, 200, content_type="application/octet-stream")
        return HTMLResponse(str(result))

    def dispatch(self, request: Request) -> Response:
        if self.static_folder and (
            request.path == self.static_url_path
            or request.path.startswith(self.static_url_path + "/")
        ):
            return self.serve_static(request)

        for func in self.before_request_funcs:
            result = func(request)
            if isinstance(result, Response):
                return result

        route, params = self.router.match(request.method, request.path)
        request.route = route
        request.endpoint = route.endpoint
        request.path_params = params

        if self.csrf_enabled and request.method in _PROTECTED_METHODS:
            token = request.headers.get("X-CSRF-Token") or request.form.get("_csrf")
            if not check_csrf(request.session, token):
                raise HTTPError(400, "CSRF 校验失败，请刷新页面后重试。")

        response = self.make_response(route.func(request, **params))
        for func in self.after_request_funcs:
            updated = func(request, response)
            if isinstance(updated, Response):
                response = updated
        return response

    # ------------------------------------------------------------------
    # WSGI entry point
    # ------------------------------------------------------------------
    def __call__(self, environ, start_response):
        request = Request(environ)
        request.session = Session.load(
            request, self.secret_key, self.session_max_age, self.session_cookie
        )
        try:
            response = self.dispatch(request)
        except HTTPError as exc:
            response = self.handle_http_error(request, exc)
        except Exception:
            response = self.handle_exception(request)
        try:
            request.session.save(
                response,
                self.secret_key,
                self.session_max_age,
                self.session_cookie,
                secure=request.is_secure(),
            )
        except Exception:  # pragma: no cover - cookie encoding should not fail
            if self.debug:
                raise
        return response(environ, start_response)

    # ------------------------------------------------------------------
    # Errors and static files
    # ------------------------------------------------------------------
    def handle_http_error(self, request, exc: HTTPError) -> Response:
        handler = self.error_handlers.get(exc.status)
        if handler is not None:
            try:
                response = self.make_response(handler(request, exc))
                response.status = exc.status
            except HTTPError:
                raise
            except Exception:
                response = self.default_error_response(exc.status, exc.message)
        else:
            response = self.default_error_response(exc.status, exc.message)
        for key, value in (exc.headers or {}).items():
            response.headers.setdefault(key, value)
        return response

    def default_error_response(self, status: int, message: str = "") -> Response:
        if self.templates.directory:
            candidate = os.path.join(self.templates.directory, "errors", f"{status}.html")
            if os.path.isfile(candidate):
                try:
                    html = self.templates.render(
                        f"errors/{status}.html",
                        {"status": status, "message": message, "url_for": self.url_for},
                    )
                    return HTMLResponse(html, status)
                except TemplateError:
                    pass
        title = f"{status} {Response(status).status_text}"
        body = (
            "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\">"
            f"<title>{escape(title)}</title>"
            "<style>body{font-family:system-ui,sans-serif;margin:4rem auto;max-width:40rem;"
            "color:#222}h1{font-size:2.5rem;margin:0 0 .5rem}p{color:#666}</style>"
            f"<h1>{escape(title)}</h1><p>{escape(message)}</p>"
            '<p><a href="/">返回首页</a></p></html>'
        )
        return HTMLResponse(body, status)

    def handle_exception(self, request) -> Response:
        trace = traceback.format_exc()
        handler = self.error_handlers.get(500)
        if handler is not None:
            try:
                response = self.make_response(handler(request, HTTPError(500)))
                response.status = 500
                return response
            except Exception:
                pass
        if self.debug:
            return TextResponse(trace, 500)
        self.log_exception(trace)
        return self.default_error_response(500, "服务器内部错误")

    def log_exception(self, trace: str) -> None:
        import sys

        sys.stderr.write(trace if trace.endswith("\n") else trace + "\n")

    def serve_static(self, request) -> Response:
        relative = request.path[len(self.static_url_path):].lstrip("/")
        if not relative:
            raise HTTPError(404)
        root = self.static_folder
        full = os.path.abspath(os.path.join(root, relative.replace("/", os.sep)))
        if full != root and not full.startswith(root + os.sep):
            raise HTTPError(404)
        if not os.path.isfile(full):
            raise HTTPError(404)
        mime, _ = mimetypes.guess_type(full)
        mime = mime or "application/octet-stream"
        if mime.startswith("text/") or mime in (
            "application/javascript",
            "application/json",
            "image/svg+xml",
        ):
            mime += "; charset=utf-8"
        with open(full, "rb") as handle:
            data = handle.read()
        response = Response(data, 200, content_type=mime)
        response.set_header(
            "Cache-Control", "no-cache" if self.debug else "public, max-age=3600"
        )
        return response

    # ------------------------------------------------------------------
    # Running and testing
    # ------------------------------------------------------------------
    def run(self, host: str = "127.0.0.1", port: int = 8000, **kwargs):
        from .server import serve

        serve(self, host=host, port=port, **kwargs)

    def test_client(self):
        from .testing import Client

        return Client(self)


