"""Tests for the template engine."""

import os
import tempfile
import unittest

from pyforum.templates import TemplateError, TemplateLoader


class TemplateTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.loader = TemplateLoader(self._tmp.name)

    def write(self, name, source):
        path = os.path.join(self._tmp.name, name)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)

    def render(self, source, **context):
        self.write("test.html", source)
        return self.loader.get("test.html").render(context)


class OutputTests(TemplateTestCase):
    def test_plain_text_and_variables(self):
        self.assertEqual(self.render("Hello {{ name }}!", name="Cline"), "Hello Cline!")

    def test_missing_variable_renders_empty(self):
        self.assertEqual(self.render("[{{ missing }}]"), "[]")
        self.assertEqual(self.render("[{{ user.name.first }}]"), "[]")

    def test_html_is_escaped_by_default(self):
        result = self.render("{{ value }}", value="<script>alert(1)</script>")
        self.assertEqual(result, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_safe_filter_keeps_html(self):
        self.assertEqual(self.render("{{ value|safe }}", value="<b>ok</b>"), "<b>ok</b>")

    def test_numeric_expressions(self):
        self.assertEqual(self.render("{{ 1 + 2 * 3 }}"), "7")

    def test_builtin_whitelist(self):
        self.assertEqual(self.render("{{ len(items) }}", items=[1, 2, 3]), "3")

    def test_dangerous_expressions_are_blocked(self):
        self.assertEqual(self.render("[{{ __import__('os') }}]"), "[]")
        self.assertEqual(self.render("[{{ open('x') }}]"), "[]")

    def test_comments_are_removed(self):
        self.assertEqual(self.render("a{# hidden #}b"), "ab")


class FilterTests(TemplateTestCase):
    def test_common_filters(self):
        self.assertEqual(self.render("{{ name|upper }}", name="cline"), "CLINE")
        self.assertEqual(self.render("{{ name|lower }}", name="CLINE"), "cline")
        self.assertEqual(self.render("{{ '  x  '|trim }}"), "x")
        self.assertEqual(self.render("{{ items|length }}", items="abcd"), "4")
        self.assertEqual(self.render("{{ missing|default('匿名') }}"), "匿名")
        self.assertEqual(self.render("{{ ''|default('空') }}"), "空")
        self.assertEqual(self.render("{{ words|join('-') }}", words=["a", "b"]), "a-b")

    def test_truncate(self):
        self.assertEqual(self.render("{{ 'abcdefgh'|truncate(4, '…') }}"), "abcd…")

    def test_filter_chain(self):
        self.assertEqual(self.render("{{ name|trim|upper }}", name="  ab  "), "AB")

    def test_unknown_filter_is_an_error(self):
        with self.assertRaises(TemplateError):
            self.render("{{ name|nope }}", name="x")


class ControlFlowTests(TemplateTestCase):
    def test_if_elif_else(self):
        source = "{% if n > 2 %}big{% elif n == 2 %}two{% else %}small{% endif %}"
        self.assertEqual(self.render(source, n=5), "big")
        self.assertEqual(self.render(source, n=2), "two")
        self.assertEqual(self.render(source, n=1), "small")

    def test_if_with_missing_value(self):
        self.assertEqual(self.render("{% if user %}yes{% else %}no{% endif %}"), "no")

    def test_for_loop(self):
        self.assertEqual(self.render("{% for x in items %}{{ x }},{% endfor %}", items=[1, 2]), "1,2,")

    def test_for_empty(self):
        source = "{% for x in items %}{{ x }}{% empty %}none{% endfor %}"
        self.assertEqual(self.render(source, items=[]), "none")
        self.assertEqual(self.render(source, items=[7]), "7")

    def test_nested_loops(self):
        source = "{% for row in rows %}{% for cell in row %}{{ cell }}{% endfor %};{% endfor %}"
        self.assertEqual(self.render(source, rows=[[1, 2], [3]]), "12;3;")

    def test_set(self):
        self.assertEqual(self.render("{% set x = 4 %}{{ x }}"), "4")

    def test_missing_endif(self):
        with self.assertRaises(TemplateError):
            self.render("{% if x %}oops")

    def test_unknown_tag(self):
        with self.assertRaises(TemplateError):
            self.render("{% wrong %}")


class InheritanceTests(TemplateTestCase):
    def test_extends_and_blocks(self):
        self.write(
            "base.html",
            "<html><title>{% block title %}默认{% endblock %}</title>"
            "<body>{% block content %}base{% endblock %}</body></html>",
        )
        self.write(
            "child.html",
            "{% extends 'base.html' %}{% block content %}Hello {{ name }}{% endblock %}",
        )
        result = self.loader.get("child.html").render({"name": "Cline"})
        self.assertIn("<title>默认</title>", result)
        self.assertIn("Hello Cline", result)

    def test_multi_level_inheritance(self):
        self.write("base.html", "[{% block a %}A{% endblock %}|{% block b %}B{% endblock %}]")
        self.write("middle.html", "{% extends 'base.html' %}{% block a %}M{% endblock %}")
        self.write("leaf.html", "{% extends 'middle.html' %}{% block b %}L{% endblock %}")
        self.assertEqual(self.loader.get("leaf.html").render(), "[M|L]")

    def test_include(self):
        self.write("partial.html", "<{{ name }}>")
        self.write("page.html", "start{% include 'partial.html' %}end")
        self.assertEqual(self.loader.get("page.html").render({"name": "x"}), "start<x>end")

    def test_missing_template(self):
        with self.assertRaises(TemplateError):
            self.loader.get("nope.html")

    def test_path_traversal_is_blocked(self):
        with self.assertRaises(TemplateError):
            self.loader.get("../outside.html")


if __name__ == "__main__":
    unittest.main()
