import json
from http.server import BaseHTTPRequestHandler
from common.db import latest, route_stations
from analysis import analyze
from scenarios import SCENARIO_ID, create, get

ALLOWED = {"MAD-SEV", "SIM-FICTION-001"}


class Handler(BaseHTTPRequestHandler):
    def send_json(self, obj, status=200):
        raw = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        return json.loads(
            self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 100000))
            or b"{}"
        )

    def do_GET(self):
        if self.path == "/health":
            return self.send_json({"ok": True})
        if self.path.startswith("/api/route/"):
            route_id = self.path.split("/api/route/", 1)[1]
            if route_id not in ALLOWED:
                return self.send_json({"error": "route not allowed"}, 404)
            is_real = route_id == "MAD-SEV"
            return self.send_json(
                {
                    "route_id": route_id,
                    "trains": (
                        latest(route_id) if is_real else (get() or {}).get("trains", [])
                    ),
                    "stations": (
                        route_stations(route_id)
                        if is_real
                        else {"stations": [], "station_variants": []}
                    ),
                    "source": "renfe_gtfsrt" if is_real else "synthetic",
                }
            )
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path == "/api/simulate":
            sid, p = create()
            return self.send_json(
                {
                    "scenario_id": sid,
                    "route_id": p["route_id"],
                    "trains": p["trains"],
                    "label": "SINTÉTICO · NO OPERACIONAL",
                }
            )
        if self.path == "/api/analyze":
            try:
                body = self.body()
            except Exception:
                return self.send_json({"error": "invalid json"}, 400)
            route_id = body.get("route_id")
            if route_id not in ALLOWED:
                return self.send_json(
                    {"error": "route_id must be MAD-SEV or SIM-FICTION-001"}, 400
                )
            if route_id == "MAD-SEV":
                payload = {
                    "route_id": route_id,
                    "route_name": "Madrid–Sevilla",
                    "source": "renfe_gtfsrt",
                    "trains": latest(route_id),
                    "stations": route_stations(route_id),
                }
            else:
                payload = get(str(body.get("scenario_id", SCENARIO_ID)))
            if not payload:
                return self.send_json(
                    {"error": "scenario not found; call /api/simulate first"}, 404
                )
            return self.send_json(analyze(payload))
        return self.send_json({"error": "not found"}, 404)

    def log_message(self, *_):
        pass
