"""The demo forum shipped with pyforum.

Run it with ``python run.py`` from the project root, or build a fresh
application in your own code::

    from forum import create_app

    app = create_app(database="forum.db")
"""

from __future__ import annotations

from .app import DEFAULT_DB, create_app

__all__ = ["create_app", "DEFAULT_DB"]
