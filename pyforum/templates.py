"""A tiny, dependency free template engine.

Syntax overview::

    {{ expression }}              output a value (HTML escaped by default)
    {{ value|filter(arg) }}       filters: safe, length, upper, lower, trim,
                                  default, truncate, join, escape, date
    {# a comment #}
    {% if cond %} ... {% elif cond %} ... {% else %} ... {% endif %}
    {% for item in items %} ... {% empty %} ... {% endfor %}
    {% set name = expression %}
    {% include "partial.html" %}
    {% extends "base.html" %}
    {% block content %} ... {% endblock %}

Templates are compiled to Python source once and cached.  Expressions are
evaluated with an empty ``__builtins__`` mapping plus a small whitelist of
safe builtins, so a template cannot import modules or open files.
"""

from __future__ import annotations

import os
import re
import threading

from .utils import Markup, Undefined, escape, format_ts, undefined

__all__ = ["Template", "TemplateLoader", "TemplateError", "template_filter", "Markup"]


class TemplateError(Exception):
    """Raised for parse, compile or render problems."""


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------

_FILTERS = {}


def template_filter(name: str = None):
    """Register a filter usable as ``{{ value|name }}``."""

    def register(func):
        key = name or func.__name__
        _FILTERS[key] = func
        # Keep expressions able to reach filters registered after import time.
        # ``_SAFE_GLOBALS`` is defined below; the loop after its definition
        # copies the filters registered so far into it.
        safe_globals = globals().get("_SAFE_GLOBALS")
        if safe_globals is not None:
            safe_globals["_f_" + key] = func
        return func

    return register


@template_filter("safe")
def _f_safe(value):
    if value is None or value is undefined:
        return Markup("")
    return Markup(str(value))


@template_filter("escape")
def _f_escape(value):
    return escape(value)


@template_filter("length")
def _f_length(value):
    try:
        return len(value)
    except TypeError:
        return 0


@template_filter("upper")
def _f_upper(value):
    return str(value).upper()


@template_filter("lower")
def _f_lower(value):
    return str(value).lower()


@template_filter("trim")
def _f_trim(value):
    return str(value).strip()


@template_filter("capitalize")
def _f_capitalize(value):
    return str(value).capitalize()


@template_filter("default")
def _f_default(value, fallback=""):
    if value is undefined or value is None or value == "":
        return fallback
    return value


@template_filter("truncate")
def _f_truncate(value, length=80, end="…"):
    text = str(value)
    if len(text) <= int(length):
        return text
    return text[: int(length)].rstrip() + str(end)


@template_filter("join")
def _f_join(value, separator=", "):
    try:
        return separator.join(str(item) for item in value)
    except TypeError:
        return ""


@template_filter("date")
def _f_date(value, fmt="%Y-%m-%d %H:%M"):
    return format_ts(value, str(fmt))


# Whitelisted names available while evaluating expressions.  Templates never
# get ``__import__``, ``open`` or any other builtin that touches the system.
_SAFE_GLOBALS = {
    "__builtins__": {},
    "len": len,
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "list": list,
    "tuple": tuple,
    "dict": dict,
    "set": set,
    "min": min,
    "max": max,
    "sum": sum,
    "abs": abs,
    "round": round,
    "sorted": sorted,
    "reversed": reversed,
    "enumerate": enumerate,
    "zip": zip,
    "range": range,
    "any": any,
    "all": all,
    "Markup": Markup,
}

for _filter_name, _filter_func in _FILTERS.items():
    _SAFE_GLOBALS["_f_" + _filter_name] = _filter_func

del _filter_name, _filter_func


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------

_FILTER_CALL_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:\((?P<args>.*)\))?$", re.S)
_EXPR_CACHE = {}
_EXPR_LOCK = threading.Lock()


def _split_top_level(source: str, separator: str = ","):
    """Split on ``separator`` while respecting quotes and brackets."""
    parts = []
    buffer = []
    quote_char = None
    depth = 0
    for char in source:
        if quote_char:
            buffer.append(char)
            if char == quote_char:
                quote_char = None
            continue
        if char in "'\"":
            quote_char = char
            buffer.append(char)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        if char == separator and depth == 0:
            parts.append("".join(buffer))
            buffer = []
            continue
        buffer.append(char)
    parts.append("".join(buffer))
    return parts


def _build_expression(source: str) -> str:
    """Turn ``a.b|upper|default("x")`` into plain Python source."""
    stages = [part.strip() for part in _split_top_level(source.strip(), "|")]
    stages = [stage for stage in stages if stage]
    if not stages:
        raise TemplateError("empty expression")
    python = stages[0]
    for stage in stages[1:]:
        match = _FILTER_CALL_RE.match(stage)
        if match is None:
            raise TemplateError(f"invalid filter expression {stage!r}")
        name = match.group("name")
        if name not in _FILTERS:
            raise TemplateError(f"unknown filter {name!r}")
        arguments = match.group("args")
        if arguments:
            parts = [part.strip() for part in _split_top_level(arguments) if part.strip()]
            python = f"_f_{name}({python}, {', '.join(parts)})"
        else:
            python = f"_f_{name}({python})"
    return python


def _compile_expression(source: str):
    python = _build_expression(source)
    with _EXPR_LOCK:
        cached = _EXPR_CACHE.get(python)
        if cached is not None:
            return cached
    try:
        code = compile(python, "<template-expression>", "eval")
    except SyntaxError as exc:
        raise TemplateError(f"invalid expression {source!r}: {exc.msg}") from None
    with _EXPR_LOCK:
        _EXPR_CACHE[python] = code
    return code


class _Context(dict):
    """Locals mapping used while evaluating template expressions.

    Unknown names resolve to :data:`undefined` (so ``{{ missing|default('x') }}``
    works) while the whitelisted builtins and filters stay reachable.
    """

    __slots__ = ()

    def __missing__(self, key):
        return _SAFE_GLOBALS.get(key, undefined)


def _evaluate(code, context):
    """Evaluate a compiled expression, turning failed lookups into
    :data:`undefined` instead of crashing the page."""
    try:
        return eval(code, _SAFE_GLOBALS, context)
    except (NameError, AttributeError, KeyError, IndexError, TypeError):
        return undefined


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.S)
_TAG_HEAD_RE = re.compile(r"([a-zA-Z_]+)\s*(.*)$", re.S)


def _tokenize(source: str):
    tokens = []
    for piece in _TOKEN_RE.split(source):
        if not piece:
            continue
        if piece.startswith("{{") and piece.endswith("}}"):
            tokens.append(("output", piece[2:-2].strip()))
        elif piece.startswith("{%") and piece.endswith("%}"):
            inner = piece[2:-2].strip()
            if not inner:
                continue
            head = _TAG_HEAD_RE.match(inner)
            if head is None:
                raise TemplateError(f"invalid tag {{% {inner} %}}")
            tokens.append(("tag", head.group(1).lower(), head.group(2).strip()))
        elif piece.startswith("{#"):
            continue
        else:
            tokens.append(("text", piece))
    return tokens


# ---------------------------------------------------------------------------
# Syntax tree
# ---------------------------------------------------------------------------


class _Node:
    __slots__ = ()


class _Text(_Node):
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


class _Output(_Node):
    __slots__ = ("code",)

    def __init__(self, code):
        self.code = code


class _If(_Node):
    __slots__ = ("branches", "else_body")

    def __init__(self, branches, else_body):
        self.branches = branches
        self.else_body = else_body


class _For(_Node):
    __slots__ = ("targets", "code", "body", "empty_body")

    def __init__(self, targets, code, body, empty_body):
        self.targets = targets
        self.code = code
        self.body = body
        self.empty_body = empty_body


class _Block(_Node):
    __slots__ = ("name", "body", "func_name")

    def __init__(self, name, body):
        self.name = name
        self.body = body
        self.func_name = None


class _Include(_Node):
    __slots__ = ("template_name",)

    def __init__(self, template_name):
        self.template_name = template_name


class _Set(_Node):
    __slots__ = ("target", "code")

    def __init__(self, target, code):
        self.target = target
        self.code = code


_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_STRING_LITERAL_RE = re.compile(r"""^(?P<quote>['"])(?P<value>.*)(?P=quote)$""", re.S)


class _Parser:
    def __init__(self, tokens, name):
        self.tokens = tokens
        self.name = name
        self.position = 0
        self.parent_name = None
        self.blocks = []

    # -- error helper ------------------------------------------------------
    def error(self, message):
        raise TemplateError(f"{self.name}: {message}")

    # -- entry point -------------------------------------------------------
    def parse(self):
        nodes, stop = self.parse_block(())
        if stop is not None:
            self.error(f"unexpected tag {{% {stop[1]} %}}")
        return nodes

    def parse_block(self, stop_tags):
        nodes = []
        while self.position < len(self.tokens):
            token = self.tokens[self.position]
            if token[0] == "tag" and token[1] in stop_tags:
                return nodes, token
            self.position += 1
            if token[0] == "text":
                nodes.append(_Text(token[1]))
            elif token[0] == "output":
                nodes.append(_Output(_compile_expression(token[1])))
            else:
                node = self.parse_tag(token)
                if node is not None:
                    nodes.append(node)
        if stop_tags:
            expected = " / ".join("{% " + tag + " %}" for tag in sorted(stop_tags))
            self.error(f"missing closing tag, expected one of: {expected}")
        return nodes, None

    # -- individual tags ---------------------------------------------------
    def parse_tag(self, token):
        tag, argument = token[1], token[2]
        if tag == "if":
            return self.parse_if(argument)
        if tag == "for":
            return self.parse_for(argument)
        if tag == "block":
            return self.parse_block_node(argument)
        if tag == "include":
            return _Include(self.parse_string_literal(argument, "include"))
        if tag == "extends":
            if self.parent_name is not None:
                self.error("only one {% extends %} is allowed")
            self.parent_name = self.parse_string_literal(argument, "extends")
            return None
        if tag == "set":
            return self.parse_set(argument)
        if tag in ("endif", "endfor", "endblock", "else", "elif", "empty"):
            self.error(f"unexpected {{% {tag} %}}")
        self.error(f"unknown tag {tag!r}")

    def parse_if(self, condition):
        body, stop = self.parse_block(("elif", "else", "endif"))
        branches = [(_compile_expression(condition), body)]
        else_body = []
        while stop is not None and stop[1] == "elif":
            condition_source = stop[2]
            self.position += 1
            body, stop = self.parse_block(("elif", "else", "endif"))
            branches.append((_compile_expression(condition_source), body))
        if stop is not None and stop[1] == "else":
            self.position += 1
            else_body, stop = self.parse_block(("endif",))
        if stop is None:
            self.error("missing {% endif %}")
        self.position += 1
        return _If(branches, else_body)

    def parse_for(self, specification):
        match = re.match(r"^(.+?)\s+in\s+(.+)$", specification, re.S)
        if match is None:
            self.error("a for loop must look like 'for item in items'")
        targets = match.group(1).strip()
        for target in targets.split(","):
            if not _IDENTIFIER_RE.match(target.strip()):
                self.error(f"unsupported loop target {targets!r}")
        code = _compile_expression(match.group(2))
        body, stop = self.parse_block(("empty", "endfor"))
        empty_body = []
        if stop is not None and stop[1] == "empty":
            self.position += 1
            empty_body, stop = self.parse_block(("endfor",))
        if stop is None:
            self.error("missing {% endfor %}")
        self.position += 1
        return _For(targets, code, body, empty_body)

    def parse_block_node(self, argument):
        name = argument.strip()
        if not _IDENTIFIER_RE.match(name):
            self.error(f"invalid block name {name!r}")
        body, stop = self.parse_block(("endblock",))
        if stop is None:
            self.error(f"missing {{% endblock %}} for block {name!r}")
        self.position += 1
        node = _Block(name, body)
        self.blocks.append(node)
        return node

    def parse_set(self, argument):
        target, separator, expression = argument.partition("=")
        target = target.strip()
        if not separator or not _IDENTIFIER_RE.match(target):
            self.error("set must look like 'set name = expression'")
        return _Set(target, _compile_expression(expression))

    def parse_string_literal(self, argument, tag):
        match = _STRING_LITERAL_RE.match(argument.strip())
        if match is None:
            self.error(f"{{% {tag} %}} expects a quoted template name")
        return match.group("value")


# ---------------------------------------------------------------------------
# Code generation
# ---------------------------------------------------------------------------


def _make_out(buffer):
    """Return a small ``out(value)`` function that escapes and buffers."""
    append = buffer.append

    def out(value):
        if value is None or isinstance(value, Undefined):
            return
        append(str(escape(value)))

    return out


def _collect_blocks(nodes, collected):
    for node in nodes:
        if isinstance(node, _Block):
            collected.append(node)
            _collect_blocks(node.body, collected)
        elif isinstance(node, _If):
            for _, body in node.branches:
                _collect_blocks(body, collected)
            _collect_blocks(node.else_body, collected)
        elif isinstance(node, _For):
            _collect_blocks(node.body, collected)
            _collect_blocks(node.empty_body, collected)


class _CodeGen:
    def __init__(self):
        self.consts = []
        self.lines = []
        self._loop_id = 0

    def constant(self, code):
        self.consts.append(code)
        return len(self.consts) - 1

    def emit(self, indent, line):
        self.lines.append("    " * indent + line)

    def generate(self, nodes, indent=1):
        for node in nodes:
            if isinstance(node, _Text):
                self.emit(indent, f"_out(Markup({node.value!r}))")
            elif isinstance(node, _Output):
                index = self.constant(node.code)
                self.emit(indent, f"_out(_e(_c[{index}], _ctx))")
            elif isinstance(node, _Set):
                index = self.constant(node.code)
                self.emit(indent, f"_ctx[{node.target!r}] = _e(_c[{index}], _ctx)")
            elif isinstance(node, _Include):
                self.emit(indent, f"_include({node.template_name!r}, _ctx, _blocks, _out)")
            elif isinstance(node, _If):
                self._generate_if(node, indent)
            elif isinstance(node, _For):
                self._generate_for(node, indent)
            elif isinstance(node, _Block):
                self.emit(indent, f"if {node.name!r} in _blocks:")
                self.emit(indent + 1, f"_blocks[{node.name!r}](_ctx, _blocks, _out)")
                self.emit(indent, "else:")
                self.emit(indent + 1, f"{node.func_name}(_ctx, _blocks, _out)")
            else:  # pragma: no cover - defensive
                raise TemplateError(f"unsupported node {node!r}")

    def _generate_body(self, nodes, indent):
        start = len(self.lines)
        self.generate(nodes, indent)
        if len(self.lines) == start:
            self.emit(indent, "pass")

    def _generate_if(self, node, indent):
        for position, (code, body) in enumerate(node.branches):
            index = self.constant(code)
            keyword = "if" if position == 0 else "elif"
            self.emit(indent, f"{keyword} _e(_c[{index}], _ctx):")
            self._generate_body(body, indent + 1)
        if node.else_body:
            self.emit(indent, "else:")
            self._generate_body(node.else_body, indent + 1)

    def _generate_for(self, node, indent):
        index = self.constant(node.code)
        self._loop_id += 1
        loop_id = self._loop_id
        iterator = f"_iter_{loop_id}"
        ran = f"_ran_{loop_id}"
        self.emit(indent, f"{iterator} = _e(_c[{index}], _ctx) or ()")
        if node.empty_body:
            self.emit(indent, f"{ran} = False")
        self.emit(indent, f"for {node.targets} in {iterator}:")
        for name in (part.strip() for part in node.targets.split(",")):
            self.emit(indent + 1, f"_ctx[{name!r}] = {name}")
        if node.empty_body:
            self.emit(indent + 1, f"{ran} = True")
        self._generate_body(node.body, indent + 1)
        if node.empty_body:
            self.emit(indent, f"if not {ran}:")
            self._generate_body(node.empty_body, indent + 1)


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------


class Template:
    """A compiled template.

    ``{% extends %}`` is resolved at render time: the inheritance chain is
    walked from the child to the root, and the block functions of the most
    derived template win.  This keeps parent templates fully reusable.
    """

    def __init__(self, source: str, name: str, loader):
        self.source = source
        self.name = name
        self.loader = loader
        self.parent_name = None
        self.block_funcs = {}
        self._render = None
        self._compile()

    # -- compilation -------------------------------------------------------
    def _compile(self):
        parser = _Parser(_tokenize(self.source), self.name)
        nodes = parser.parse()
        self.parent_name = parser.parent_name

        block_nodes = []
        _collect_blocks(nodes, block_nodes)
        for index, node in enumerate(block_nodes):
            node.func_name = f"_block_{index}"

        generator = _CodeGen()
        generator.generate(nodes, 1)
        source_lines = ["def _render(_ctx, _blocks, _out):"]
        source_lines.extend(generator.lines or ["    pass"])

        for node in block_nodes:
            generator.lines = []
            generator.generate(node.body, 1)
            source_lines.append("")
            source_lines.append(f"def {node.func_name}(_ctx, _blocks, _out):")
            source_lines.extend(generator.lines or ["    pass"])

        module_globals = dict(_SAFE_GLOBALS)
        module_globals.update(
            {
                "_c": list(generator.consts),
                "_e": _evaluate,
                "_include": self._include,
                "__builtins__": {},
            }
        )
        source_text = "\n".join(source_lines)
        try:
            compiled = compile(source_text, f"<template {self.name}>", "exec")
        except SyntaxError as exc:  # pragma: no cover - defensive
            raise TemplateError(f"{self.name}: could not compile template: {exc}") from None
        namespace = {}
        exec(compiled, module_globals, namespace)
        self._render = namespace["_render"]
        self.block_funcs = {
            node.name: namespace[node.func_name] for node in block_nodes
        }

    # -- rendering ---------------------------------------------------------
    def resolve_blocks(self):
        chain = []
        template = self
        while template is not None:
            if any(template is seen for seen in chain):
                raise TemplateError(f"{self.name}: circular template inheritance")
            chain.append(template)
            template = self.loader.get(template.parent_name) if template.parent_name else None
        blocks = {}
        for entry in reversed(chain):
            blocks.update(entry.block_funcs)
        return chain[-1], blocks

    def _include(self, template_name, context, blocks, out):
        template = self.loader.get(template_name)
        root, merged = template.resolve_blocks()
        root._render(context, merged, out)

    def render(self, context=None) -> str:
        root, blocks = self.resolve_blocks()
        buffer = []
        root._render(_Context(context or {}), blocks, _make_out(buffer))
        return "".join(buffer)

    def __repr__(self) -> str:
        return f"<Template {self.name!r}>"


class TemplateLoader:
    """Loads templates from a directory and caches compiled versions."""

    def __init__(self, directory: str = None, auto_reload: bool = True):
        self.directory = os.path.abspath(directory) if directory else None
        self.auto_reload = auto_reload
        self._cache = {}
        self._lock = threading.RLock()

    def _resolve(self, name: str) -> str:
        if not self.directory:
            raise TemplateError("no template directory configured")
        full = os.path.abspath(os.path.join(self.directory, name))
        root = self.directory
        if full != root and not full.startswith(root + os.sep):
            raise TemplateError(f"template path escapes the template folder: {name!r}")
        return full

    def get(self, name: str) -> Template:
        with self._lock:
            path = self._resolve(name)
            try:
                modified = os.path.getmtime(path)
            except OSError:
                raise TemplateError(f"template {name!r} not found") from None
            cached = self._cache.get(name)
            if cached is not None and (not self.auto_reload or cached[0] == modified):
                return cached[1]
            with open(path, "r", encoding="utf-8") as handle:
                source = handle.read()
            template = Template(source, name, self)
            self._cache[name] = (modified, template)
            return template

    def render(self, name: str, context=None) -> str:
        return self.get(name).render(context)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()




