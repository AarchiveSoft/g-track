"""HTTP transport for the Api. Runs in background threads, independent of Qt.

The endpoints themselves are documented in api.py. Any 2xx answer counts as delivered on the
phone; anything else makes the phone retry later.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from .api import Api, Response

log = logging.getLogger(__name__)

MAX_BODY_BYTES = 64 * 1024
TOKEN_HEADER = "X-Auth-Token"


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR would let a second instance bind the same port silently.
    allow_reuse_address = False
    allow_reuse_port = False
    daemon_threads = True

    def __init__(self, port: int, api: Api) -> None:
        super().__init__(("0.0.0.0", port), _RequestHandler)
        self.api = api


class _RequestHandler(BaseHTTPRequestHandler):
    server: _Server
    timeout = 5
    server_version = "G-Track"
    sys_version = ""

    def do_GET(self) -> None:
        self._dispatch("GET", None)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY_BYTES:
            self._send(Response(400, {"status": "error", "message": "Missing or too large body"}))
            return
        self._dispatch("POST", self.rfile.read(length))

    def _dispatch(self, method: str, body: bytes | None) -> None:
        url = urlsplit(self.path)
        try:
            response = self.server.api.handle(
                method, url.path, dict(parse_qsl(url.query)), self.headers.get(TOKEN_HEADER) or "",
                body, self.client_address[0], self.headers.get("Host") or "",
            )
        except Exception:
            log.exception("Request %s %s failed", method, url.path)
            response = Response(500, {"status": "error", "message": "Internal error"})
        self._send(response)

    def _send(self, response: Response) -> None:
        if response.is_html:
            body = response.body.encode("utf-8")
            content_type = "text/html; charset=utf-8"
        else:
            body = json.dumps(response.body, ensure_ascii=False).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        self.send_response(response.status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        log.debug("%s - %s", self.client_address[0], format % args)


class ReceiverServer:
    """Owns the listening socket. start() raises OSError if the port is taken."""

    def __init__(self, api: Api) -> None:
        self._api = api
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int | None:
        return self._server.server_address[1] if self._server else None

    def start(self, port: int) -> None:
        self.stop()
        self._server = _Server(port, self._api)
        self._thread = threading.Thread(target=self._server.serve_forever, name="gtrack-http", daemon=True)
        self._thread.start()
        log.info("Listening on port %s", self.port)

    def stop(self) -> None:
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        self._server = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
