"""URL routing with typed converters and reverse URL generation."""

from __future__ import annotations

import re
from urllib.parse import quote

from .response import HTTPError

__all__ = ["Route", "Router", "CONVERTERS"]

# name -> (regular expression, python type)
CONVERTERS = {
    "str": (r"[^/]+", str),
    "int": (r"\d+", int),
    "float": (r"\d+(?:\.\d+)?", float),
    "path": (r".*", str),
    "slug": (r"[-a-zA-Z0-9_]+", str),
    "uuid": (r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", str),
}

_PARAM_RE = re.compile(r"<(?:(?P<conv>[a-zA-Z_]+):)?(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)>")


class Route:
    """One rule such as ``/topic/<int:topic_id>``."""

    def __init__(self, rule: str, endpoint: str, func, methods=("GET",)):
        if not rule.startswith("/"):
            rule = "/" + rule
        self.rule = rule
        self.endpoint = endpoint
        self.func = func
        self.methods = tuple(sorted({m.upper() for m in methods}))
        self.converters = {}
        self.regex = re.compile("^" + self._build_pattern() + "$")

    def _build_pattern(self) -> str:
        pattern = []
        position = 0
        for match in _PARAM_RE.finditer(self.rule):
            pattern.append(re.escape(self.rule[position:match.start()]))
            conv_name = match.group("conv") or "str"
            name = match.group("name")
            if conv_name not in CONVERTERS:
                raise ValueError(f"unknown converter {conv_name!r} in rule {self.rule!r}")
            pattern.append(f"(?P<{name}>{CONVERTERS[conv_name][0]})")
            self.converters[name] = CONVERTERS[conv_name][1]
            position = match.end()
        pattern.append(re.escape(self.rule[position:]))
        joined = "".join(pattern)
        if joined != "/" and not joined.endswith("/"):
            joined += "/?"
        return joined

    def match(self, path: str):
        """Return converted path parameters, or ``None`` when not matching."""
        match = self.regex.match(path)
        if match is None:
            return None
        params = {}
        for name, convert in self.converters.items():
            params[name] = convert(match.group(name))
        return params

    def build(self, values: dict) -> str:
        missing = [name for name in self.converters if name not in values]
        if missing:
            raise ValueError(f"missing values {missing} for rule {self.rule!r}")

        def replace(match):
            name = match.group("name")
            return quote(str(values[name]), safe="")

        return _PARAM_RE.sub(replace, self.rule)

    def __repr__(self) -> str:
        return f"<Route {self.rule} -> {self.endpoint} {self.methods}>"


class Router:
    """Ordered collection of :class:`Route` objects."""

    def __init__(self):
        self.routes = []
        self._by_endpoint = {}

    def add(self, rule: str, func, endpoint: str = None, methods=("GET",)):
        endpoint = endpoint or getattr(func, "__name__", "view")
        if endpoint in self._by_endpoint:
            raise ValueError(f"endpoint {endpoint!r} is already registered")
        route = Route(rule, endpoint, func, methods)
        self.routes.append(route)
        self._by_endpoint[endpoint] = route
        return route

    def match(self, method: str, path: str):
        method = method.upper()
        allowed = set()
        for route in self.routes:
            params = route.match(path)
            if params is None:
                continue
            if method in route.methods or (method == "HEAD" and "GET" in route.methods):
                return route, params
            allowed.update(route.methods)
        if allowed:
            raise HTTPError(405, headers={"Allow": ", ".join(sorted(allowed))})
        raise HTTPError(404)

    def url_for(self, endpoint: str, **values) -> str:
        try:
            route = self._by_endpoint[endpoint]
        except KeyError:
            raise ValueError(f"unknown endpoint {endpoint!r}") from None
        return route.build(values)

    def endpoint_exists(self, endpoint: str) -> bool:
        return endpoint in self._by_endpoint

    def __iter__(self):
        return iter(self.routes)

    def __len__(self):
        return len(self.routes)
