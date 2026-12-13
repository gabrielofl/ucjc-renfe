"""Data sources → cleaned records. Live: Renfe open data (positions and delays, GTFS Realtime; timetables,
GTFS) and Trenalia (Adif/Renfe incidents; Ouigo/Iryo timetables). Offline: deterministic simulator on seed stations.

The cleaning itself is in notebooks/limpieza_datos.ipynb (loaded by services/collector/cleaning.py): this
module downloads the raw feeds, hands them to it, and places Ouigo/Iryo on the rails by timetable.

    train    = {id, product, origin, destination, next_station, next_lat, next_lon, next_arrival,
                lat, lon, delay_min, route:[[lat,lon],...], observed_at}
    incident = {id, title, detail, line, severity, lat, lon, observed_at}
"""

from __future__ import annotations

import io
import json
import math
import re
import time
import zipfile
from datetime import UTC, datetime

import logging

import httpx

from services.collector import cleaning, railgraph
from services.common import config, db, geo

LOG = logging.getLogger(__name__)

HEADERS = {"User-Agent": "rail-control-center-academic/1.0"}


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _stations() -> list[dict]:
    return db.query("SELECT code, name, lat, lon FROM stations")


# ------------------------------------------------------------------- live
GTFS_FILES = ("routes.txt", "trips.txt", "stop_times.txt", "stops.txt")
_TIMETABLE: dict = {"key": None, "data": None}
_ROUTES: dict[str, list] = {}


def _timetable(client: httpx.Client) -> dict:
    """Renfe's high-speed timetable, downloaded once a day and kept in DATA_DIR. If the download fails, the
    last one saved is used: an older timetable still names the trains, a missing one stops the live feed."""
    path = config.DATA_DIR / "renfe_gtfs.zip"
    today = datetime.now(config.LOCAL_TZ).date()
    if not path.exists() or datetime.fromtimestamp(path.stat().st_mtime, config.LOCAL_TZ).date() != today:
        try:
            content = client.get(config.RENFE_GTFS_URL, timeout=60).raise_for_status().content
            zipfile.ZipFile(io.BytesIO(content)).testzip()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".tmp").write_bytes(content)
            path.with_suffix(".tmp").replace(path)
        except (httpx.HTTPError, zipfile.BadZipFile, OSError) as exc:
            if not path.exists():
                raise
            LOG.warning("renfe timetable download failed, using the saved one: %s", exc)
    key = (path.stat().st_mtime, frozenset(config.HS_PRODUCTS))
    if _TIMETABLE["key"] != key:
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n).decode("utf-8-sig") for n in GTFS_FILES}
        _TIMETABLE.update(key=key, data=cleaning.leer_horarios(files, config.HS_PRODUCTS))
        _ROUTES.clear()
    return _TIMETABLE["data"]


def _on_tracks(trip_id: str, stops: list) -> list:
    """The train's stops joined along our high-speed tracks, once per trip; straight lines where that fails."""
    if trip_id not in _ROUTES:
        on_network = [tuple(p) for p in stops if railgraph.nearest(tuple(p))[1] <= railgraph.STATION_KM]
        routed = railgraph.route_through(on_network) if len(on_network) >= 2 else None
        points = routed[0][:: max(1, len(routed[0]) // 400)] if routed else stops
        _ROUTES[trip_id] = [[round(a, 5), round(b, 5)] for a, b in points]
    return _ROUTES[trip_id]


def fetch_live_trains(client: httpx.Client) -> list[dict]:
    base = config.RENFE_GTFS_RT_URL
    positions = client.get(f"{base}/vehicle_positions_LD.json").raise_for_status().json()
    updates = client.get(f"{base}/trip_updates_LD.json").raise_for_status().json()
    timetable = _timetable(client)
    trains = cleaning.limpiar_trenes(positions, updates, timetable, _stations())
    trips = {str((e.get("vehicle") or {}).get("vehicle", {}).get("label")): e["vehicle"]["trip"]["tripId"]
             for e in positions.get("entity", []) if (e.get("vehicle") or {}).get("trip")}
    for t in trains:
        trip = timetable["viajes"].get(trips.get(t["id"]), {}).get("completo")
        if trip and t["route"]:
            t["route"] = _on_tracks(trip, t["route"])
    return trains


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
            raw_lat, raw_lon = cleaning.a_numero(item.get("lat")), cleaning.a_numero(item.get("lon"))
            snapped = _snap_to_tracks(raw_lat, raw_lon) if cleaning.posicion_valida(raw_lat, raw_lon) else None
            if not snapped:
                continue  # cannot put it on a line: better not to draw it than to draw it in a field
            (lat, lon), method = snapped, "horario, ajustado a la vía más cercana"
            next_name, next_arr = nxt.get("name", ""), nxt.get("arrival") or ""
        if not cleaning.posicion_valida(lat, lon):
            continue
        out.append({
            "id": tid, "operator": str(item.get("company") or item.get("product") or ""),
            "product": str(item.get("product") or ""), "estimated": True,
            "precision_m": cleaning.a_numero(item.get("precisionM"), int), "method": method,
            "origin": (item.get("origin") or {}).get("name", ""), "destination": (item.get("dest") or {}).get("name", ""),
            "next_station": next_name, "next_arrival": next_arr,
            "next_lat": None, "next_lon": None, "lat": lat, "lon": lon,
            "delay_min": None,  # these operators publish no live delay
            "route": route, "observed_at": local.astimezone(UTC).isoformat(timespec="seconds"),
        })
    return out


def fetch_live_incidents(client: httpx.Client) -> list[dict]:
    payload = client.get(f"{config.TRENALIA_URL}/incidents").raise_for_status().json()
    return cleaning.limpiar_incidencias(payload, _stations(), config.INCIDENT_STATION_KM)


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
                trains, errors["renfe"] = [], f"{type(exc).__name__}: {exc}"[:300]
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
