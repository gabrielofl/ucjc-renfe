"""Renfe GTFS-RT normalizer; intentionally stores only the live route slice."""

import json, math, os, sys
from pathlib import Path

try:
    from common.source_catalog import SOURCE_BY_ID
    from common.normalizer import normalize_source
    from common.http_fetch import fetch_json
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.source_catalog import SOURCE_BY_ID
    from common.normalizer import normalize_source
    from common.http_fetch import fetch_json

FEED_URL = os.getenv("RENFE_FEED_URL", SOURCE_BY_ID["renfe_positions"]["url"])
ROUTE_ID = "MAD-SEV"
# Kept for producing a small physical-infrastructure context map only. Train route
# membership is established by exact GTFS-RT trip_id -> static GTFS trip_id matching.
CORRIDOR = [
    (-3.690583, 40.406259),
    (-3.913343, 38.985086),
    (-4.111612, 38.691415),
    (-4.571081, 38.255445),
    (-4.789505, 37.888505),
    (-5.974836, 37.392404),
]


def distance_to_segment_km(point, a, b):
    lat0 = math.radians(point[1])
    scale_x = 111.32 * math.cos(lat0)
    scale_y = 110.57
    px, py = point[0] * scale_x, point[1] * scale_y
    ax, ay = a[0] * scale_x, a[1] * scale_y
    bx, by = b[0] * scale_x, b[1] * scale_y
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def corridor_distance_km(lon, lat):
    p = (lon, lat)
    return min(distance_to_segment_km(p, a, b) for a, b in zip(CORRIDOR, CORRIDOR[1:]))


def normalize(payload, route_trip_ids):
    out = []
    for record in normalize_source("renfe_positions", payload):
        trip_id = record.get("trip_id") or ""
        if trip_id not in route_trip_ids or not record.get("observed_at"):
            continue
        out.append(
            {
                "route_id": ROUTE_ID,
                "train_id": (record.get("train_id") or "unknown")[:80],
                "trip_id": trip_id[:100],
                "lat": record["lat"],
                "lon": record["lon"],
                "status": (record.get("status") or "")[:40],
                "stop_id": (record.get("next_stop") or "")[:40],
                "observed_at": record["observed_at"],
                "source": "renfe_gtfsrt",
            }
        )
    return out


def fetch():
    return fetch_json(FEED_URL, timeout=20)[0]


def fetch_with_meta():
    return fetch_json(FEED_URL, timeout=20)
