"""Application level tests: dispatch, sessions, CSRF, static files, errors."""

import json
import os
import tempfile
import unittest

from pyforum import App, Redirect
from pyforum.security import CSRF_SESSION_KEY
from pyforum.sessions import flash, get_flashed_messages, unsign

SECRET = "test-secret-key"


def read_session_cookie(value):
    payload = unsign(value, SECRET)
    if payload is None:
        return None
    return json.loads(payload.decode("utf-8"))["data"]


class AppTestCase(unittest.TestCase):
    csrf = False

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.templates = os.path.join(self.root, "templates")
        self.static = os.path.join(self.root, "static")
        os.makedirs(os.path.join(self.templates, "errors"))
        os.makedirs(self.static)
        self.write_template("index.html", "<h1>{{ title }}</h1>")
        self.write_template("form.html", "<form>{{ csrf_input() }}</form>")
        with open(os.path.join(self.static, "app.css"), "w", encoding="utf-8") as handle:
            handle.write("body{color:#333}")
        with open(os.path.join(self.root, "secret.txt"), "w", encoding="utf-8") as handle:
            handle.write("top secret")

        self.app = App(
            secret_key=SECRET,
            template_folder=self.templates,
            static_folder=self.static,
            static_url_path="/static",
        )
        if self.csrf:
            self.app.enable_csrf()
        self.register(self.app)
        self.client = self.app.test_client()

    def write_template(self, name, source):
        path = os.path.join(self.templates, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)

    def register(self, app):
        @app.get("/")
        def index(request):
            return app.render(request, "index.html", title="论坛首页")

        @app.get("/api/ping")
        def ping(request):
            return {"ok": True, "path": request.path}

        @app.get("/teapot")
        def teapot(request):
            return "short and stout", 418

        @app.get("/form")
        def form_page(request):
            return app.render(request, "form.html")

        @app.get("/missing-template")
        def missing_template(request):
            return app.render(request, "nope.html")

        @app.get("/boom")
        def boom(request):
            raise RuntimeError("kaboom")

        @app.get("/sessions/set")
        def set_session(request):
            request.session["user"] = "cline"
            return Redirect("/sessions/read")

        @app.get("/sessions/read")
        def read_session(request):
            return f"user={request.session.get('user', 'anonymous')}"

        @app.get("/flash")
        def make_flash(request):
            flash(request.session, "欢迎回来", "success")
            return Redirect("/flash/read")

        @app.get("/flash/read")
        def read_flash(request):
            return "|".join(get_flashed_messages(request.session))

        @app.post("/echo")
        def echo(request):
            return {"form": request.form, "json": request.json}

        @app.post("/post-only")
        def post_only(request):
            return "created", 201


class DispatchTests(AppTestCase):
    def test_html_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("<h1>论坛首页</h1>", response.text)
        self.assertIn("text/html", response.header("Content-Type"))

    def test_dict_becomes_json(self):
        response = self.client.get("/api/ping")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "path": "/api/ping"})
        self.assertIn("application/json", response.header("Content-Type"))

    def test_tuple_sets_status(self):
        response = self.client.get("/teapot")
        self.assertEqual(response.status_code, 418)
        self.assertEqual(response.text, "short and stout")

    def test_unknown_path_returns_404(self):
        response = self.client.get("/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("404", response.text)

    def test_trailing_slash_is_optional(self):
        self.assertEqual(self.client.get("/teapot/").status_code, 418)

    def test_method_not_allowed(self):
        response = self.client.get("/post-only")
        self.assertEqual(response.status_code, 405)
        self.assertIn("POST", response.header("Allow"))

    def test_head_has_no_body(self):
        response = self.client.open("/", "HEAD")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"")
        self.assertTrue(int(response.header("Content-Length")) > 0)

    def test_broken_template_returns_500(self):
        response = self.client.get("/missing-template")
        self.assertEqual(response.status_code, 500)
        self.assertIn("服务器内部错误", response.text)

    def test_unexpected_exception_returns_500(self):
        response = self.client.get("/boom")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("kaboom", response.text)


class DebugTests(AppTestCase):
    def test_traceback_is_shown_in_debug_mode(self):
        self.app.debug = True
        response = self.client.get("/boom")
        self.assertEqual(response.status_code, 500)
        self.assertIn("RuntimeError", response.text)
        self.assertIn("kaboom", response.text)


class ErrorHandlerTests(AppTestCase):
    def test_custom_404_handler(self):
        @self.app.errorhandler(404)
        def not_found(request, error):
            return f"missing: {request.path}", 404

        response = self.client.get("/nope")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.text, "missing: /nope")

    def test_custom_500_handler(self):
        @self.app.errorhandler(500)
        def server_error(request, error):
            return "oops", 500

        response = self.client.get("/boom")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.text, "oops")

    def test_error_template_is_used_when_present(self):
        self.write_template("errors/404.html", "<p>{{ status }} {{ message }}</p>")
        response = self.client.get("/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("404", response.text)


class SessionTests(AppTestCase):
    def test_session_survives_redirect(self):
        response = self.client.get("/sessions/set")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.header("Location"), "/sessions/read")
        self.assertIn("session", self.client.cookies)
        self.assertEqual(self.client.get("/sessions/read").text, "user=cline")

    def test_session_cookie_is_signed_and_http_only(self):
        response = self.client.get("/sessions/set")
        cookie_header = response.header("Set-Cookie")
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("SameSite=Lax", cookie_header)
        self.assertEqual(read_session_cookie(self.client.cookies["session"]), {"user": "cline"})

    def test_tampered_cookie_is_ignored(self):
        self.client.get("/sessions/set")
        self.client.cookies["session"] = self.client.cookies["session"][:-3] + "abc"
        self.assertEqual(self.client.get("/sessions/read").text, "user=anonymous")

    def test_anonymous_session_has_no_cookie(self):
        self.client.get("/sessions/read")
        self.assertNotIn("session", self.client.cookies)

    def test_flash_is_shown_once(self):
        self.client.get("/flash")
        self.assertEqual(self.client.get("/flash/read").text, "欢迎回来")
        self.assertEqual(self.client.get("/flash/read").text, "")


class StaticTests(AppTestCase):
    def test_serves_file(self):
        response = self.client.get("/static/app.css")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "body{color:#333}")
        self.assertIn("text/css", response.header("Content-Type"))

    def test_missing_file(self):
        self.assertEqual(self.client.get("/static/nope.css").status_code, 404)

    def test_directory_listing_is_not_available(self):
        self.assertEqual(self.client.get("/static").status_code, 404)

    def test_path_traversal_is_blocked(self):
        response = self.client.get("/static/../secret.txt")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("top secret", response.text)


class FormTests(AppTestCase):
    def test_urlencoded_form(self):
        response = self.client.post("/echo", data={"title": "你好", "body": "内容"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["form"], {"title": "你好", "body": "内容"})
        self.assertIsNone(response.json()["json"])

    def test_json_body(self):
        response = self.client.post("/echo", json={"title": "json"})
        self.assertEqual(response.json()["json"], {"title": "json"})
        self.assertEqual(response.json()["form"], {})

    def test_query_string_is_kept(self):
        response = self.client.post("/echo?from=query", data={"a": "1"})
        self.assertEqual(response.status_code, 200)


class HookTests(unittest.TestCase):
    def test_before_request_can_short_circuit(self):
        app = App(secret_key="s")
        app.before_request(lambda request: Redirect("/login"))
        app.get("/private")(lambda request: "secret")
        response = app.test_client().get("/private")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.header("Location"), "/login")

    def test_after_request_can_add_headers(self):
        app = App(secret_key="s")

        def add_header(request, response):
            response.set_header("X-Powered-By", "pyforum")

        app.after_request(add_header)
        app.get("/")(lambda request: "hi")
        self.assertEqual(app.test_client().get("/").header("X-Powered-By"), "pyforum")

    def test_context_processor(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "context.html"), "w", encoding="utf-8") as handle:
                handle.write("site={{ site }}")
            app = App(secret_key="s", template_folder=folder)
            app.context_processor(lambda request: {"site": "PyForum"})
            app.get("/")(lambda request: app.render(request, "context.html"))
            self.assertEqual(app.test_client().get("/").text, "site=PyForum")


class CsrfTests(AppTestCase):
    csrf = True

    def fetch_token(self):
        response = self.client.get("/form")
        self.assertEqual(response.status_code, 200)
        payload = read_session_cookie(self.client.cookies["session"])
        return payload[CSRF_SESSION_KEY]

    def test_form_contains_token(self):
        token = self.fetch_token()
        body = self.client.get("/form").text
        self.assertIn('name="_csrf"', body)
        self.assertIn(token, body)

    def test_post_without_token_is_rejected(self):
        response = self.client.post("/echo", data={"a": "1"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("CSRF", response.text)

    def test_post_with_wrong_token_is_rejected(self):
        self.fetch_token()
        response = self.client.post("/echo", data={"a": "1", "_csrf": "wrong"})
        self.assertEqual(response.status_code, 400)

    def test_post_with_token_succeeds(self):
        token = self.fetch_token()
        response = self.client.post("/echo", data={"a": "1", "_csrf": token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["form"]["a"], "1")

    def test_header_token_is_accepted(self):
        token = self.fetch_token()
        response = self.client.post("/echo", json={"a": 1}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["json"], {"a": 1})

    def test_get_is_not_protected(self):
        self.assertEqual(self.client.get("/form").status_code, 200)


if __name__ == "__main__":
    unittest.main()
