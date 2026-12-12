"""Official Spanish rail geometry from the CNIG/IGN IGR-RT OGC API."""

import json, math, os, sys, tempfile
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
SERVICES_DIR = ROOT / "services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))
from common.http_fetch import fetch_bytes
from common.source_catalog import SOURCE_BY_ID

CNIG_SOURCE = SOURCE_BY_ID["cnig_igr_rt"]
DATA_FILE = ROOT / "frontend" / "data" / "rail_network.geojson"
API = CNIG_SOURCE["url"]
RAIL_COLLECTION = "railwaylink"
STATION_COLLECTION = "railwaystationnode"
LIMIT = 5000
ATTRIBUTION = CNIG_SOURCE["attribution"]
_CACHE = None
_CACHE_MTIME = 0
_GRID = None
_SEGMENTS = None
_CELL = 0.08


def _page(collection, offset, extra=()):
    query = urlencode(
        [("f", "json"), ("limit", str(LIMIT)), ("offset", str(offset)), *extra]
    )
    url = f"{API}/{collection}/items?{query}"
    raw, _ = fetch_bytes(url, accept="application/json", timeout=90)
    return json.loads(raw)


def _coords(geometry):
    coords = geometry.get("coordinates", [])
    if geometry.get("type") == "LineString":
        return [[round(p[0], 6), round(p[1], 6)] for p in coords]
    if geometry.get("type") == "Point":
        return [round(coords[0], 6), round(coords[1], 6)]
    return coords


def _collect(collection, extra=()):
    out = []
    offset = 0
    total = None
    while total is None or offset < total:
        page = _page(collection, offset, extra)
        if total is None:
            total = int(page.get("numberMatched") or 0)
        features = page.get("features", [])
        if not features:
            break
        for f in features:
            props = f.get("properties") or {}
            geom = f.get("geometry")
            if not geom:
                continue
            if collection == "railwaylink":
                if props.get("fictitious") != "false":
                    continue
                clean = {
                    "kind": "rail",
                    "id": f.get("id", ""),
                    "gauge_mm": props.get("nominalgauge"),
                    "gauge": props.get("nominalgaugecategory"),
                    "tracks": props.get("numberoftracks"),
                    "electrified": props.get("electrified"),
                    "updated": props.get("fecha_alta"),
                }
            else:
                clean = {
                    "kind": "station",
                    "id": f.get("id", ""),
                    "name": props.get("nombre") or f.get("id", "Estación"),
                    "code": props.get("stationcode"),
                    "use": props.get("use"),
                    "platforms": props.get("n_andenes"),
                    "form": props.get("formofnode"),
                    "updated": props.get("fecha_alta"),
                }
            out.append(
                {
                    "type": "Feature",
                    "id": f.get("id"),
                    "geometry": {"type": geom["type"], "coordinates": _coords(geom)},
                    "properties": clean,
                }
            )
        offset += len(features)
        if len(features) < LIMIT:
            break
    return out


def download():
    global _CACHE, _CACHE_MTIME, _GRID, _SEGMENTS
    rails = _collect(
        RAIL_COLLECTION,
        [
            ("fictitious", "false"),
            (
                "properties",
                "id_tramo,fictitious,nominalgaugecategory,numberoftracks,electrified,fecha_alta,nominalgauge",
            ),
        ],
    )
    stations = _collect(
        STATION_COLLECTION,
        [
            (
                "properties",
                "id_estfc,stationcode,use,nombre,n_andenes,formofnode,fecha_alta",
            )
        ],
    )
    data = {
        "type": "FeatureCollection",
        "source": CNIG_SOURCE["name"],
        "attribution": ATTRIBUTION,
        "license": CNIG_SOURCE["license"],
        "url": CNIG_SOURCE["endpoints"][0],
        "features": rails + stations,
    }
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=DATA_FILE.parent, delete=False
    ) as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        temp = f.name
    os.replace(temp, DATA_FILE)
    _CACHE = data
    _CACHE_MTIME = DATA_FILE.stat().st_mtime_ns
    _GRID = None
    _SEGMENTS = None
    return len(rails), len(stations)


def load():
    global _CACHE, _CACHE_MTIME
    if not DATA_FILE.exists():
        return None
    mtime = DATA_FILE.stat().st_mtime_ns
    if _CACHE is None or mtime != _CACHE_MTIME:
        _CACHE = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        _CACHE_MTIME = mtime
        _GRID = None
        _SEGMENTS = None
    return _CACHE


def _track_grid():
    global _GRID, _SEGMENTS
    if _GRID is not None:
        return _GRID, _SEGMENTS
    grid = {}
    segments = []
    for feature in (load() or {}).get("features", []):
        props = feature.get("properties", {})
        if props.get("kind") != "rail":
            continue
        coords = feature.get("geometry", {}).get("coordinates", [])
        for a, b in zip(coords, coords[1:]):
            i = len(segments)
            segments.append((a, b, props))
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            for gy in range(math.floor(y0 / _CELL), math.floor(y1 / _CELL) + 1):
                for gx in range(math.floor(x0 / _CELL), math.floor(x1 / _CELL) + 1):
                    grid.setdefault((gx, gy), []).append(i)
    _GRID, _SEGMENTS = grid, segments
    return grid, segments


def nearest_track(lat, lon):
    grid, segments = _track_grid()
    gx, gy = math.floor(lon / _CELL), math.floor(lat / _CELL)
    candidates = set()
    for y in range(gy - 1, gy + 2):
        for x in range(gx - 1, gx + 2):
            candidates.update(grid.get((x, y), ()))
    best = None
    lat_scale = 111.32
    lon_scale = 111.32 * math.cos(math.radians(lat))
    px, py = lon * lon_scale, lat * lat_scale
    for i in candidates:
        a, b, props = segments[i]
        ax, ay = a[0] * lon_scale, a[1] * lat_scale
        bx, by = b[0] * lon_scale, b[1] * lat_scale
        vx, vy = bx - ax, by - ay
        length = vx * vx + vy * vy
        t = max(0, min(1, ((px - ax) * vx + (py - ay) * vy) / length)) if length else 0
        distance = ((px - (ax + t * vx)) ** 2 + (py - (ay + t * vy)) ** 2) ** 0.5
        if best is None or distance < best[0]:
            nearest_lon = (ax + t * vx) / lon_scale
            nearest_lat = (ay + t * vy) / lat_scale
            best = (distance, props, nearest_lon, nearest_lat)
    if not best:
        return None
    distance, props, nearest_lon, nearest_lat = best
    return {
        "segment": props.get("id"),
        "distance_km": round(distance, 3),
        "lon": nearest_lon,
        "lat": nearest_lat,
        "gauge_mm": props.get("gauge_mm"),
        "electrified": props.get("electrified"),
        "tracks": props.get("tracks"),
    }


def tracks_in_bounds(west, south, east, north, limit=5000):
    """Return only physical rail segments intersecting a map viewport."""
    grid, segments = _track_grid()
    gx0, gx1 = math.floor(west / _CELL), math.floor(east / _CELL)
    gy0, gy1 = math.floor(south / _CELL), math.floor(north / _CELL)
    candidates = set()
    for gy in range(gy0, gy1 + 1):
        for gx in range(gx0, gx1 + 1):
            candidates.update(grid.get((gx, gy), ()))
    features = []
    for index in sorted(candidates):
        a, b, props = segments[index]
        if max(a[0], b[0]) < west or min(a[0], b[0]) > east:
            continue
        if max(a[1], b[1]) < south or min(a[1], b[1]) > north:
            continue
        features.append({
            "type": "Feature",
            "id": props.get("id"),
            "geometry": {"type": "LineString", "coordinates": [a, b]},
            "properties": {"kind": "rail"},
        })
        if len(features) >= limit:
            break
    return {
        "type": "FeatureCollection",
        "source": "IGR-RT CNIG/IGN",
        "attribution": CNIG_SOURCE["attribution"],
        "features": features,
    }
def match_trains(trains):
    return [
        {
            "id": t["id"],
            "nearest_track": nearest_track(float(t["lat"]), float(t["lon"])),
        }
        for t in trains
        if t.get("lat") is not None and t.get("lon") is not None
    ][:100]
