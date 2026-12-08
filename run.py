#!/usr/bin/env python
"""Start the demo forum.

    python run.py                 # http://127.0.0.1:8000/
    python run.py --port 5000
    python run.py --db demo.db --debug
"""

from __future__ import annotations

import argparse

from forum import create_app
from pyforum.server import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the pyforum demo forum.")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    parser.add_argument("--db", default=None, help="SQLite file (default: forum.db next to this script)")
    parser.add_argument("--no-seed", action="store_true", help="do not insert the demo content")
    parser.add_argument("--debug", action="store_true", help="debug mode: tracebacks and template reload")
    args = parser.parse_args()

    app = create_app(database=args.db, debug=args.debug, seed=not args.no_seed)
    print("演示账号: admin / admin123 (管理员), demo / demo1234")
    serve(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
