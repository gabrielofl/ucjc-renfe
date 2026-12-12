"""Standalone frontend dev server: static files, API proxy, and SSE live reload."""

import json, os, sys, time, urllib.error, urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
PORT = int(os.getenv("RAIL_FRONTEND_PORT", "5173"))
HOST = os.getenv("RAIL_FRONTEND_HOST", "127.0.0.1")
BACKEND = os.getenv("RAIL_BACKEND_URL", "http://127.0.0.1:8001")
STARTUP_STATUS = os.getenv("RAIL_STARTUP_STATUS", "")


def stamp():
    files = []
    for directory in (ROOT, PROJECT / "backend"):
        for p in directory.rglob("*"):
            if (
                p.is_file()
                and p.suffix in (".html", ".css", ".js", ".py", ".json", ".geojson")
                and "__pycache__" not in p.parts
            ):
                files.append((str(p), p.stat().st_mtime_ns))
    return tuple(sorted(files))


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        if self.path == "/__reload":
            return self.live_reload()
        if self.path.startswith("/api/"):
            return self.proxy()
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self.proxy()
        self.send_error(404)

    def proxy(self):
        if self.path.split("?", 1)[0] == "/api/startup" and STARTUP_STATUS:
            try:
                payload = Path(STARTUP_STATUS).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return
            except OSError:
                pass
        body = (
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.command == "POST"
            else None
        )
        req = urllib.request.Request(
            BACKEND + self.path,
            data=body,
            method=self.command,
            headers={
                "Content-Type": self.headers.get("Content-Type", "application/json")
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=210) as response:
                code, payload, ctype = (
                    response.status,
                    response.read(),
                    response.headers.get("Content-Type", "application/json"),
                )
        except urllib.error.HTTPError as e:
            code, payload, ctype = (
                e.code,
                e.read(),
                e.headers.get("Content-Type", "application/json"),
            )
        except Exception as e:
            code, payload, ctype = (
                502,
                json.dumps(
                    {"error": f"Backend no disponible en {BACKEND}: {e}"}
                ).encode(),
                "application/json",
            )
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def live_reload(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        current = stamp()
        try:
            while True:
                time.sleep(0.4)
                updated = stamp()
                if updated != current:
                    time.sleep(0.8)
                    self.wfile.write(b"data: reload\n\n")
                    self.wfile.flush()
                    current = stamp()
                else:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except OSError:
            pass

    def log_message(self, *_):
        pass


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Browsers routinely close live-reload or API connections during a
        # refresh. Those disconnects are expected and do not indicate a server
        # failure; preserve the normal traceback for other exceptions.
        error = sys.exc_info()[1]
        if isinstance(error, (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


if __name__ == "__main__":
    print(f"Frontend: http://{HOST}:{PORT}  →  API proxy: {BACKEND}")
    server = QuietThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()
