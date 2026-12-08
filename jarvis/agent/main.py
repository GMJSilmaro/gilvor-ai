"""GILVOR local HTTP server — static UI + vault graph JSON (stdlib only)."""

from __future__ import annotations

import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from agent.data import JARVIS_ROOT, is_demo
from agent.vault import index_to_graph, index_vault

UI_ROOT = JARVIS_ROOT / "ui"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _load_graph_payload() -> dict:
    index = index_vault()
    payload = index_to_graph(index)
    payload["demo"] = is_demo()
    return payload


class GilvorHandler(BaseHTTPRequestHandler):
    """Serve ui/ static files and /api/graph from the live vault index."""

    server_version = "GILVOR/0.2"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _safe_ui_path(self, url_path: str) -> Path | None:
        rel = url_path.lstrip("/")
        if not rel or rel.endswith("/"):
            rel = (rel + "index.html") if rel else "index.html"
        candidate = (UI_ROOT / rel).resolve()
        try:
            candidate.relative_to(UI_ROOT.resolve())
        except ValueError:
            return None
        return candidate

    def do_GET(self) -> None:  # noqa: N802 — stdlib handler API
        parsed = urlparse(self.path)
        path = parsed.path or "/"

        if path == "/api/graph":
            try:
                self._send_json(200, _load_graph_payload())
            except OSError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path == "/api/health":
            self._send_json(200, {"ok": True, "demo": is_demo()})
            return

        file_path = self._safe_ui_path(path)
        if file_path is None:
            self._send_json(403, {"error": "forbidden"})
            return
        if not file_path.is_file():
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return

        content_type, _ = mimetypes.guess_type(str(file_path))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type.endswith("+json"):
            content_type = f"{content_type}; charset=utf-8"
        try:
            body = file_path.read_bytes()
        except OSError as exc:
            self._send_json(500, {"error": str(exc)})
            return
        self._send(200, body, content_type)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    host = DEFAULT_HOST
    port = DEFAULT_PORT
    if len(args) >= 1:
        port = int(args[0])
    if len(args) >= 2:
        host = args[1]

    if not UI_ROOT.is_dir():
        print(f"UI root missing: {UI_ROOT}", file=sys.stderr)
        return 1

    server = ThreadingHTTPServer((host, port), GilvorHandler)
    print(f"GILVOR UI  http://{host}:{port}/")
    print(f"Graph API  http://{host}:{port}/api/graph")
    print(f"Demo mode  {is_demo()}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
