"""A threaded WSGI development server, standard library only."""

from __future__ import annotations

import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

__all__ = ["ThreadingWSGIServer", "RequestHandler", "serve"]


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    """Handle each request in its own thread so slow views do not block."""

    daemon_threads = True
    allow_reuse_address = True


class RequestHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        sys.stderr.write(
            "%s - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), format % args)
        )


def serve(app, host: str = "127.0.0.1", port: int = 8000, quiet: bool = False):
    """Serve ``app`` until interrupted."""
    httpd = make_server(
        host,
        int(port),
        app,
        server_class=ThreadingWSGIServer,
        handler_class=RequestHandler,
    )
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    if not quiet:
        print(f"pyforum 正在运行: http://{display_host}:{httpd.server_port}/  (Ctrl+C 停止)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        if not quiet:
            print("\n已停止。")
    finally:
        httpd.server_close()
