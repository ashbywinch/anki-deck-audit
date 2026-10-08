"""AnkiConnect client tests — a real local HTTP server, never mocks."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar, override

import pytest

from anki_deck_audit.ankiconnect import AnkiConnect, AnkiConnectError


class _Handler(BaseHTTPRequestHandler):
    response: ClassVar[dict[str, Any]] = {"result": None, "error": None}

    def do_POST(self) -> None:  # noqa: N802 — HTTP verb
        length = int(self.headers["Content-Length"])
        self.rfile.read(length)
        body = json.dumps(self._response()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @classmethod
    def _response(cls) -> dict[str, Any]:
        return cls.response

    @override
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        del format, args


@pytest.fixture()
def server() -> Any:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def test_invoke_returns_result(server: Any) -> None:
    _Handler.response = {"result": 6, "error": None}
    port = server.server_address[1]
    client = AnkiConnect(f"http://127.0.0.1:{port}")
    assert client.invoke("version") == 6


def test_invoke_raises_on_anki_error(server: Any) -> None:
    _Handler.response = {"result": None, "error": "boom"}
    port = server.server_address[1]
    client = AnkiConnect(f"http://127.0.0.1:{port}")
    with pytest.raises(AnkiConnectError, match="boom"):
        client.invoke("version")


def test_invoke_raises_when_unreachable() -> None:
    client = AnkiConnect("http://127.0.0.1:1")
    with pytest.raises(AnkiConnectError):
        client.invoke("version")