"""Tests for routing and reverse URL generation."""

import unittest

from pyforum.response import HTTPError
from pyforum.routing import Route, Router


class RouteTests(unittest.TestCase):
    def test_static_rule(self):
        route = Route("/about", "about", lambda request: None)
        self.assertEqual(route.match("/about"), {})
        self.assertEqual(route.match("/about/"), {})
        self.assertIsNone(route.match("/about/extra"))

    def test_int_converter(self):
        route = Route("/topic/<int:topic_id>", "topic", None)
        self.assertEqual(route.match("/topic/42"), {"topic_id": 42})
        self.assertIsNone(route.match("/topic/abc"))

    def test_slug_and_path_converters(self):
        route = Route("/b/<slug:board>/files/<path:rest>", "files", None)
        self.assertEqual(
            route.match("/b/python/files/docs/a.txt"),
            {"board": "python", "rest": "docs/a.txt"},
        )

    def test_reverse_url(self):
        route = Route("/topic/<int:topic_id>", "topic", None)
        self.assertEqual(route.build({"topic_id": 7}), "/topic/7")

    def test_reverse_url_escapes_values(self):
        route = Route("/u/<str:name>", "profile", None)
        self.assertEqual(route.build({"name": "a b/c"}), "/u/a%20b%2Fc")

    def test_reverse_url_missing_value(self):
        route = Route("/topic/<int:topic_id>", "topic", None)
        with self.assertRaises(ValueError):
            route.build({})


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.router = Router()
        self.router.add("/", lambda request: "root", endpoint="index")
        self.router.add(
            "/posts/<int:post_id>",
            lambda request, post_id: post_id,
            endpoint="post",
            methods=("GET", "POST"),
        )

    def test_match(self):
        route, params = self.router.match("GET", "/posts/3")
        self.assertEqual(route.endpoint, "post")
        self.assertEqual(params, {"post_id": 3})

    def test_not_found(self):
        with self.assertRaises(HTTPError) as context:
            self.router.match("GET", "/missing")
        self.assertEqual(context.exception.status, 404)

    def test_method_not_allowed(self):
        with self.assertRaises(HTTPError) as context:
            self.router.match("DELETE", "/posts/3")
        self.assertEqual(context.exception.status, 405)
        self.assertIn("Allow", context.exception.headers)

    def test_head_falls_back_to_get(self):
        route, _ = self.router.match("HEAD", "/posts/3")
        self.assertEqual(route.endpoint, "post")

    def test_url_for(self):
        self.assertEqual(self.router.url_for("post", post_id=9), "/posts/9")
        self.assertEqual(self.router.url_for("index"), "/")

    def test_url_for_unknown_endpoint(self):
        with self.assertRaises(ValueError):
            self.router.url_for("nope")

    def test_duplicate_endpoint(self):
        with self.assertRaises(ValueError):
            self.router.add("/other", lambda request: None, endpoint="index")

    def test_unknown_converter(self):
        with self.assertRaises(ValueError):
            self.router.add("/x/<bogus:value>", lambda request, value: value, endpoint="bogus")


if __name__ == "__main__":
    unittest.main()
