"""HTTP endpoints; data source access and orchestration stay in services/modules."""

import json, time, hashlib, urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from . import db, sources, agents, network_data, notification_hooks

ROOT = Path(__file__).parent.parent
FRONT = ROOT / "frontend"
MAPFILE = db.DATA_DIR / "spain_network.geojson"
TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
}
METRICS = {"requests": 0, "errors": 0, "latency_ms": 0}


class Handler(BaseHTTPRequestHandler):
    def respond(self, obj, status=200, kind="application/json"):
        start = getattr(self, "started", time.time())
        if self.path.startswith("/api/") and self.path != "/api/dev-version":
            METRICS["requests"] += 1
            METRICS["errors"] += int(status >= 400)
            METRICS["latency_ms"] = round((time.time() - start) * 1000)
        raw = (
            obj.encode()
            if isinstance(obj, str)
            else json.dumps(obj, ensure_ascii=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        return json.loads(
            self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000000))
            or b"{}"
        )

    def network(self):
        data = network_data.load()
        if data:
            return data
        if MAPFILE.exists():
            data = json.loads(MAPFILE.read_text())
            if data.get("features"):
                return data
        return {
            "type": "FeatureCollection",
            "source": "IGR-RT CNIG/IGN",
            "attribution": network_data.ATTRIBUTION,
            "features": [],
        }

    def do_GET(self):
        self.started = time.time()
        path = urllib.parse.urlsplit(self.path).path
        db.init()
        if path == "/api/startup":
            from .startup_status import snapshot

            status = snapshot()
            return self.respond(status)
        if path == "/api/state":
            return self.respond(
                {
                    "trains": db.trains(),
                    "metrics": {
                        **db.overview(),
                        **METRICS,
                        "model_calls": agents.MODEL_CALLS,
                    },
                }
            )
        if path == "/api/trenes-pro":
            try:
                from .trenespro import ave_map

                return self.respond(ave_map())
            except Exception as exc:
                return self.respond(
                    {"error": f"Feed de trenes.pro no disponible: {exc}"}, 503
                )
        if path == "/api/ave-routes":
            try:
                routes = db.ave_routes()
                # Bootstrap a fresh database from the same AVE-only feed used by
                # the map. Route geometry must not depend on a prior browser poll.
                if not routes:
                    from .trenespro import ave_map

                    routes = ave_map().get("routes", [])
                return self.respond({"routes": routes})
            except Exception as exc:
                return self.respond(
                    {"error": f"Catálogo de rutas AVE no disponible: {exc}"}, 503
                )
        if path == "/api/tracks":
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                west, south, east, north = [
                    float(query[key][0]) for key in ("west", "south", "east", "north")
                ]
                if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                    raise ValueError("bounds fuera de rango")
                return self.respond(network_data.tracks_in_bounds(west, south, east, north))
            except (KeyError, IndexError, TypeError, ValueError):
                return self.respond({"error": "Se requiere bbox válida"}, 400)
        if path == "/api/alerts":
            return self.respond(agents.nearby_alerts())
        if path == "/api/sources":
            return self.respond(
                {
                    "sources": sources.SOURCES,
                    "history": db.history(),
                    "inventory": db.overview(),
                    "source_runs": db.source_runs(),
                }
            )
        if path == "/api/network":
            return self.respond(self.network())
        if path == "/api/knowledge":
            return self.respond(
                json.loads(
                    (Path(__file__).parent / "knowledge/sources.json").read_text()
                )
            )
        if path == "/api/reviews":
            return self.respond(db.reviews())
        if path == "/api/messages":
            return self.respond(db.messages())
        if path == "/api/dev-version":
            files = sorted([*FRONT.glob("*"), *Path(__file__).parent.glob("*.py")])
            token = "".join(
                f"{p.name}:{p.stat().st_mtime_ns}" for p in files if p.is_file()
            )
            return self.respond({"version": hashlib.sha1(token.encode()).hexdigest()})
        f = (FRONT / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if f.is_relative_to(FRONT.resolve()) and f.is_file():
            return self.respond(f.read_text(), kind=TYPES.get(f.suffix, "text/plain"))
        return self.respond({"error": "No encontrado"}, 404)

    def do_POST(self):
        self.started = time.time()
        path = urllib.parse.urlsplit(self.path).path
        db.init()
        try:
            data = self.body()
            if path == "/api/agent":
                question = data.get("q", "")
                intent, denied = agents.validate_request(question)
                if denied:
                    return self.respond(denied)
                return self.respond(agents.orchestrate(question, intent))
            if path == "/api/notifications/approve":
                if set(data) != {"finding_id", "payload"}:
                    return self.respond({"error": "Formato no permitido"}, 400)
                result = notification_hooks.execute_validated_hook(
                    "local_demo", data["finding_id"], data["payload"]
                )
                return self.respond(result)
            if path == "/api/review":
                action = data.get("action")
                allowed = {"acknowledge", "request_cabins_simulation", "clear"}
                if action not in allowed:
                    return self.respond({"error": "Acción no permitida"}, 400)
                report = data.get("report", "")[:3000]
                rid = db.add_review(
                    data.get("alert_id", ""),
                    data.get("train_ids", [])[:20],
                    action,
                    data.get("note", "")[:500],
                    report,
                    datetime.now(timezone.utc).isoformat(),
                )
                tids = data.get("train_ids", [])[:20]
                if action == "request_cabins_simulation":
                    db.add_messages(
                        rid, tids, report, datetime.now(timezone.utc).isoformat()
                    )
                return self.respond(
                    {
                        "id": rid,
                        "status": "simulado",
                        "messages": (
                            len(tids) if action == "request_cabins_simulation" else 0
                        ),
                        "delivery": "Solo bandejas locales; no enviado a trenes",
                    }
                )
            if path == "/api/messages/respond":
                decision = data.get("decision")
                if decision not in ("request_stop_simulation", "acknowledge_only"):
                    return self.respond({"error": "Decisión no permitida"}, 400)
                ok = db.respond_message(data.get("id", ""), decision)
                return self.respond(
                    {"ok": ok, "status": "simulación local; ninguna orden transmitida"}
                )
            return self.respond({"error": "No encontrado"}, 404)
        except Exception as e:
            return self.respond({"error": str(e)}, 400)

    def log_message(self, *_):
        pass
