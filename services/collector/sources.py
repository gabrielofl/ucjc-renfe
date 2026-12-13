"""Data sources → cleaned records. Live: trenes.pro (Renfe positions + routes) and
Trenalia (Adif/Renfe incidents). Offline: deterministic simulator on seed stations.

    train    = {id, product, origin, destination, next_station, next_lat, next_lon, next_arrival,
                lat, lon, delay_min, route:[[lat,lon],...], observed_at}
    incident = {id, title, detail, line, severity, lat, lon, observed_at}
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import UTC, datetime

import logging

import httpx

from services.collector import railgraph
from services.common import config, db, geo
from services.common.text import fold

LOG = logging.getLogger(__name__)

HEADERS = {"User-Agent": "rail-control-center-academic/1.0"}
# Renfe codProduct -> commercial family. Not documented by trenes.pro: inferred from the rolling-stock
# series each code runs with (S-100/103/112 -> AVE, S-104/114 -> Avant, S-120/130 -> Alvia, 449/599 -> MD...).
PRODUCTS = {2: "AVE", 3: "Avant", 10: "Larga Distancia", 11: "Alvia", 13: "Intercity", 16: "Media Distancia",
            18: "Regional", 19: "Regional Exprés", 25: "AVE TGV", 28: "AVLO"}


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _iso(value) -> str:
    try:
        v = float(value)
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return now_iso()


def _num(value, cast=float):
    try:
        return cast(float(value))
    except (TypeError, ValueError):
        return None


def valid_position(lat, lon) -> bool:
    """Mainland Spain only (AVE services to France are dropped once they cross the border)."""
    return (lat is not None and lon is not None and 35.9 <= lat <= 43.9 and -9.6 <= lon <= 3.5
            and not (lat > 42.45 and lon > 1.7))


def _station_names() -> dict[str, dict]:
    return {r["code"]: r for r in db.query("SELECT code, name, lat, lon FROM stations WHERE code IS NOT NULL")}


def _short(name: str) -> str:
    """'Tren de L'Hospitalet de Llobregat / Estación de Metro de …' -> "L'Hospitalet de Llobregat"."""
    name = (name or "").split(" / ")[0]
    prefix = re.compile(r"^(?:Estación|Apeadero-Cargadero|Apeadero|Apartadero|Tren|Metro|Cercanías) de(?:l)? ", re.I)
    while prefix.match(name):  # "Estación de Tren de X" needs two passes
        name = prefix.sub("", name, count=1)
    return name.strip()


# ------------------------------------------------------------------- live
MAX_EARLY_MIN = 15  # a train never runs this early: larger negative values are feed errors (seen: -207 min)


def _plausible_delay(delay: int | None) -> int | None:
    return None if delay is None or delay < -MAX_EARLY_MIN else delay


def fetch_live_trains(client: httpx.Client) -> list[dict]:
    base = config.TRENESPRO_URL
    fleet = client.get(f"{base}/api/flota").raise_for_status().json()
    try:
        routes = {str(r.get("idTren")): r for r in client.get(f"{base}/api/rutas").raise_for_status().json()
                  .get("trenes", [])}
    except (httpx.HTTPError, ValueError):
        routes = {}
    stations = _station_names()

    def name(code):
        code = str(code or "").strip().zfill(5) if str(code or "").strip().isdigit() else str(code or "")
        return _short(stations[code]["name"]) if code in stations else code

    out = []
    for item in fleet.get("trenes", []):
        lat, lon = _num(item.get("latitud")), _num(item.get("longitud"))
        tid = str(item.get("codComercial") or "").strip()
        if not tid or not valid_position(lat, lon):
            continue
        code = _num(item.get("codProduct"), int)
        if code not in config.HS_PRODUCTS:  # high-speed services only
            continue
        nxt = str(item.get("codEstSig") or "").zfill(5)
        seq = (routes.get(tid) or {}).get("secuencia") or []
        route = [[p["lat"], p["lon"]] for p in seq if valid_position(_num(p.get("lat")), _num(p.get("lon")))]
        nxt_pt = next((p for p in seq if str(p.get("c", "")).zfill(5) == nxt), None) or stations.get(nxt)
        out.append({
            "id": tid,
            "product": PRODUCTS.get(code, f"producto {code}" if code is not None else ""),
            "origin": name(item.get("codOrigen")), "destination": name(item.get("codDestino")),
            "next_station": name(nxt), "next_arrival": str(item.get("horaLlegadaSigEst") or ""),
            "next_lat": nxt_pt and _num(nxt_pt.get("lat")), "next_lon": nxt_pt and _num(nxt_pt.get("lon")),
            "lat": lat, "lon": lon, "delay_min": _plausible_delay(_num(item.get("ultRetraso"), int)),
            "route": route, "observed_at": _iso(item.get("time") or fleet.get("fechaActualizacion")),
        })
    return out


# Ouigo / Iryo publish no GPS and no delays. Trenalia gives today's timetable (stops); we route the train
# stop to stop over our own high-speed network and place it on that path by the clock. Trenalia's own
# position is a straight line between stops (Madrid -> Albacete cuts across La Mancha instead of going via
# Cuenca), so we use it only when no plan exists, and only within SNAP_KM of a line. Otherwise: not shown.
SNAP_KM = 3.0
_PLANS: dict[tuple[str, str], dict | None] = {}
_TRACK_SEGMENTS: list | None = None


def _minutes(hhmm: str | None) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})", str(hhmm or ""))
    return int(m[1]) * 60 + int(m[2]) if m else None


def _xy(origin, point):
    """Local equirectangular projection in km, good enough for a few hundred km."""
    return ((point[1] - origin[1]) * 111.32 * math.cos(math.radians(origin[0])), (point[0] - origin[0]) * 110.57)


def _at(points, cum, dist):
    for i in range(len(points) - 1):
        if dist <= cum[i + 1] or i == len(points) - 2:
            leg = cum[i + 1] - cum[i]
            f = 0.0 if leg == 0 else max(0.0, min(1.0, (dist - cum[i]) / leg))
            a, b = points[i], points[i + 1]
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
    return points[-1]


def _plan(client: httpx.Client, train_id: str) -> dict | None:
    """Today's stops routed over our own high-speed network, fetched once per train and day.
    Stops off the network (e.g. where the IGN line ends before the station) are dropped, so the train
    simply is not drawn on those legs."""
    key = (train_id, datetime.now(config.LOCAL_TZ).date().isoformat())
    if key in _PLANS:
        return _PLANS[key]
    plan = None
    try:
        detail = client.get(f"{config.TRENALIA_URL}/trains/{train_id.replace(' ', '%20')}").raise_for_status().json()
        raw = []
        for st in detail.get("stops") or []:
            arr = _minutes(st.get("scheduledArrival")) or _minutes(st.get("scheduledDeparture"))
            dep = _minutes(st.get("scheduledDeparture")) or arr
            if arr is None or st.get("lat") is None:
                continue
            point = (float(st["lat"]), float(st["lon"]))
            if railgraph.nearest(point)[1] > railgraph.STATION_KM:
                continue
            while raw and arr < raw[-1]["dep"] - 720:  # past midnight
                arr += 1440
            dep += 1440 * round((arr - dep) / 1440)
            raw.append({"name": st.get("name", ""), "arr": arr, "dep": max(dep, arr), "point": point})
        routed = railgraph.route_through([r["point"] for r in raw]) if len(raw) >= 2 else None
        if routed:
            points, stop_km = routed
            cum = [0.0]
            for x, y in zip(points, points[1:], strict=False):
                cum.append(cum[-1] + geo.km(x, y))
            stops = [{**r, "dist": k} for r, k in zip(raw, stop_km, strict=True)]
            plan = {"points": points, "cum": cum, "stops": stops}
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        LOG.info("trenalia plan %s: %s", train_id, exc)
    _PLANS[key] = plan
    return plan


def _place(plan: dict, now_min: int):
    """Position on the rail path by the clock: at a stop while dwelling, otherwise linear in time between stops."""
    stops = plan["stops"]
    for now in (now_min, now_min + 1440):
        if not stops[0]["dep"] <= now <= stops[-1]["arr"]:
            continue
        for a, b in zip(stops, stops[1:], strict=False):
            if a["arr"] <= now <= a["dep"]:
                return _at(plan["points"], plan["cum"], a["dist"]), b
            if a["dep"] <= now <= b["arr"]:
                span = max(1, b["arr"] - a["dep"])
                dist = a["dist"] + (now - a["dep"]) / span * (b["dist"] - a["dist"])
                return _at(plan["points"], plan["cum"], dist), b
    return None


def _snap_to_tracks(lat, lon):
    global _TRACK_SEGMENTS
    if _TRACK_SEGMENTS is None:
        _TRACK_SEGMENTS = []
        for f in json.loads((config.SEED_DIR / "tracks.geojson").read_text(encoding="utf-8"))["features"]:
            g = f["geometry"]
            for line in g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]:
                pts = [(y, x) for x, y in line]
                _TRACK_SEGMENTS += list(zip(pts, pts[1:], strict=False))
    best = (float("inf"), None)
    for a, b in _TRACK_SEGMENTS:
        ax, ay = _xy((lat, lon), a)
        bx, by = _xy((lat, lon), b)
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        f = 0.0 if seg == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg))
        d = math.hypot(ax + f * dx, ay + f * dy)
        if d < best[0]:
            best = (d, (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return best[1] if best[0] <= SNAP_KM else None


def fetch_estimated_trains(client: httpx.Client) -> list[dict]:
    """Ouigo / Iryo, placed on the rails by timetable. Shown, never used for alerts: a guess, not an observation."""
    if not config.ESTIMATED_GROUPS:
        return []
    payload = client.get(f"{config.TRENALIA_URL}/trains",
                         params={"group": config.ESTIMATED_GROUPS, "limit": 300}).raise_for_status().json()
    local = datetime.now(config.LOCAL_TZ)
    now_min = local.hour * 60 + local.minute
    out = []
    for item in payload.get("trains", []):
        if not item.get("id"):
            continue
        tid = str(item["id"])
        nxt = item.get("next") or {}
        route, method = [], "horario sobre el trazado"
        plan = _plan(client, tid)
        placed = _place(plan, now_min) if plan else None
        if placed:
            (lat, lon), stop = placed
            next_name, next_arr = stop["name"], f"{stop['arr'] // 60 % 24:02d}:{stop['arr'] % 60:02d}"
            route = [[round(a, 5), round(b, 5)] for a, b in plan["points"][:: max(1, len(plan["points"]) // 400)]]
        else:
            snapped = _snap_to_tracks(_num(item.get("lat")), _num(item.get("lon"))) if valid_position(
                _num(item.get("lat")), _num(item.get("lon"))) else None
            if not snapped:
                continue  # cannot put it on a line: better not to draw it than to draw it in a field
            (lat, lon), method = snapped, "horario, ajustado a la vía más cercana"
            next_name, next_arr = nxt.get("name", ""), nxt.get("arrival") or ""
        if not valid_position(lat, lon):
            continue
        out.append({
            "id": tid, "operator": str(item.get("company") or item.get("product") or ""),
            "product": str(item.get("product") or ""), "estimated": True,
            "precision_m": _num(item.get("precisionM"), int), "method": method,
            "origin": (item.get("origin") or {}).get("name", ""), "destination": (item.get("dest") or {}).get("name", ""),
            "next_station": next_name, "next_arrival": next_arr,
            "next_lat": None, "next_lon": None, "lat": lat, "lon": lon,
            "delay_min": None,  # these operators publish no live delay
            "route": route, "observed_at": local.astimezone(UTC).isoformat(timespec="seconds"),
        })
    return out


_STATION_INDEX: list[tuple[str, dict]] | None = None


def locate_in_text(text: str) -> dict | None:
    """Find a seed station whose name appears in the incident text (longest match wins)."""
    global _STATION_INDEX
    if _STATION_INDEX is None:
        rows = db.query("SELECT name, lat, lon FROM stations")
        _STATION_INDEX = sorted(((fold(_short(r["name"])), r) for r in rows if len(_short(r["name"])) >= 6),
                                key=lambda x: -len(x[0]))
    folded = fold(text)
    for key, row in _STATION_INDEX:
        if re.search(rf"\b{re.escape(key)}\b", folded):
            return row
    return None


def fetch_live_incidents(client: httpx.Client) -> list[dict]:
    payload = client.get(f"{config.TRENALIA_URL}/incidents").raise_for_status().json()
    items = payload if isinstance(payload, list) else payload.get("incidents") or []
    out = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        # Only notices about train services: skip other operators' notices without services (e.g. metro)
        # and accessibility-only notices (lifts, escalators), which do not affect circulation.
        if item.get("noSvc") or item.get("effect") == "access":
            continue
        svc = item.get("svc") if isinstance(item.get("svc"), dict) else {}
        point = next((s for s in svc.get("stations", []) if valid_position(_num(s.get("lat")), _num(s.get("lon")))),
                     None)
        detail = str(item.get("text") or item.get("description") or "")[:2000]
        title = str(item.get("title") or "Incidencia")[:200]
        if point is None:
            point = locate_in_text(f"{title} {detail}")
        out.append({
            "id": f"trenalia-{item.get('id', i)}", "title": title, "detail": detail,
            "line": ", ".join(svc.get("lines") or [])[:120] or str(item.get("source") or ""),
            "severity": _num(svc.get("severity"), int),
            "lat": _num(point.get("lat")) if point else None, "lon": _num(point.get("lon")) if point else None,
            "observed_at": _iso(item.get("start")),
        })
    return [i for i in out if _hs_relevant(i)]


_HS_TEXT = re.compile(r"\b(AVE|AVLO|Avant|Alvia|alta velocidad|LAV)\b", re.IGNORECASE)
_COMMUTER = re.compile(r"^(?:C|R|RG|RT|RL|T)\d|Cercan|Rodalies", re.IGNORECASE)


def _hs_relevant(incident: dict) -> bool:
    """Keep incidents that mention high-speed services, or non-commuter incidents near a high-speed station.
    Commuter-only notices (Cercanías/Rodalies lines, station lifts) do not affect AVE circulation."""
    if _HS_TEXT.search(f"{incident['title']} {incident['detail']}"):
        return True
    if incident["lat"] is None or _COMMUTER.search(incident["line"] or "") or _COMMUTER.search(incident["title"]):
        return False
    return any(geo.km((incident["lat"], incident["lon"]), (s["lat"], s["lon"])) <= config.INCIDENT_STATION_KM
               for s in _station_names().values())


# --------------------------------------------------------------- simulator
_SIM_START = time.time()


def _along(points, fraction):
    legs = [geo.km(points[i], points[i + 1]) for i in range(len(points) - 1)]
    target = fraction * sum(legs)
    for i, leg in enumerate(legs):
        if target <= leg or i == len(legs) - 1:
            f = min(1.0, target / leg) if leg else 0
            a, b = points[i], points[i + 1]
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), i + 1
        target -= leg
    return points[-1], len(points) - 1


def simulate(at: float | None = None) -> tuple[list[dict], list[dict]]:
    net = json.loads((config.SEED_DIR / "offline_network.json").read_text(encoding="utf-8"))
    st, routes = net["stations"], {r["id"]: r for r in net["routes"]}
    t = at or time.time()
    elapsed = (t - _SIM_START) / 60
    observed = datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds")
    trains = []
    for spec in net["trains"]:
        r = routes[spec["route"]]
        stops = r["stops"][::-1] if spec.get("reverse") else r["stops"]
        pts = [(st[s][1], st[s][2]) for s in stops]
        (lat, lon), nxt = _along(pts, (spec["offset"] + elapsed / r["minutes"]) % 1.0)
        delay = min(45, spec["delay"] + int(elapsed * 1.5)) if spec.get("growing") else spec["delay"]
        trains.append({
            "id": spec["id"], "product": spec["id"].split()[0] + " (simulado)",
            "origin": st[stops[0]][0], "destination": st[stops[-1]][0],
            "next_station": st[stops[nxt]][0], "next_lat": pts[nxt][0], "next_lon": pts[nxt][1], "next_arrival": "",
            "lat": round(lat, 5), "lon": round(lon, 5), "delay_min": delay,
            "route": [list(p) for p in pts], "observed_at": observed,
        })
    return trains, [{**i, "severity": 2, "observed_at": observed} for i in net["incidents"]]


# ------------------------------------------------------------------ facade
def fetch_all() -> dict:
    errors: dict[str, str] = {}
    if config.DATA_MODE in ("live", "auto"):
        with httpx.Client(timeout=15, headers=HEADERS, follow_redirects=True) as client:
            try:
                trains = fetch_live_trains(client)
            except Exception as exc:
                trains, errors["trenes.pro"] = [], f"{type(exc).__name__}: {exc}"[:300]
            try:
                incidents = fetch_live_incidents(client)
            except Exception as exc:
                incidents, errors["trenalia"] = [], f"{type(exc).__name__}: {exc}"[:300]
            try:
                estimated = fetch_estimated_trains(client)
            except Exception as exc:
                estimated, errors["trenalia-horarios"] = [], f"{type(exc).__name__}: {exc}"[:300]
            trains = trains + estimated if trains else trains
        if trains or config.DATA_MODE == "live":
            return {"trains": trains, "incidents": incidents, "source": "live", "errors": errors}
    trains, incidents = simulate()
    return {"trains": trains, "incidents": incidents, "source": "offline-sim", "errors": errors}
