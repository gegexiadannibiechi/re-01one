"""Small helpers shared across the framework: escaping, missing values,
SQLite rows that support attribute access and time formatting.

Only the Python standard library is used anywhere in this package.
"""

from __future__ import annotations

import datetime as _dt
import html as _html
import time

__all__ = [
    "Undefined",
    "undefined",
    "Markup",
    "escape",
    "Record",
    "now_ts",
    "format_ts",
    "time_ago",
]


class Undefined:
    """Placeholder for a missing template value.

    Attribute and item lookups on an ``Undefined`` return another
    ``Undefined`` so long chains such as ``post.author.name`` never blow up
    inside a template.  It is always falsy and renders as an empty string.
    """

    __slots__ = ()

    def __bool__(self) -> bool:
        return False

    def __str__(self) -> str:
        return ""

    def __repr__(self) -> str:
        return "Undefined"

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0

    def __eq__(self, other) -> bool:
        return isinstance(other, Undefined) or other is None

    def __ne__(self, other) -> bool:
        return not self.__eq__(other)

    def __hash__(self) -> int:
        return 0

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return undefined

    def __getitem__(self, key):
        return undefined


undefined = Undefined()


class Markup(str):
    """A string that is already safe for HTML output."""

    __slots__ = ()

    def __html__(self) -> "Markup":
        return self


def escape(value) -> Markup:
    """HTML-escape ``value`` unless it is already :class:`Markup`."""
    if isinstance(value, Markup):
        return value
    if hasattr(value, "__html__"):
        return Markup(value.__html__())
    return Markup(_html.escape(str(value), quote=True))


class Record(dict):
    """A SQLite row that supports both ``row["title"]`` and ``row.title``."""

    __slots__ = ()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        try:
            return self[name]
        except KeyError:
            return undefined


def now_ts() -> int:
    """Current UNIX timestamp as an integer."""
    return int(time.time())


def format_ts(timestamp, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Format a UNIX timestamp in local time; invalid input yields ``""``."""
    if not timestamp:
        return ""
    try:
        return _dt.datetime.fromtimestamp(int(timestamp)).strftime(fmt)
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def time_ago(timestamp, now=None) -> str:
    """Human readable Chinese relative time, e.g. ``3 分钟前``."""
    if not timestamp:
        return ""
    try:
        timestamp = int(timestamp)
    except (TypeError, ValueError):
        return ""
    current = now_ts() if now is None else int(now)
    delta = current - timestamp
    if delta < 0:
        return "刚刚"
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{delta // 60} 分钟前"
    if delta < 86400:
        return f"{delta // 3600} 小时前"
    if delta < 86400 * 30:
        return f"{delta // 86400} 天前"
    return format_ts(timestamp, "%Y-%m-%d")
