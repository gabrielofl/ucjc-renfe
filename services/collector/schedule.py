"""Minimal route index from Renfe's official AV/LD/MD GTFS static archive."""

import csv, io, json, os, sys, zipfile
from pathlib import Path

try:
    from common.source_catalog import SOURCE_BY_ID
    from common.http_fetch import fetch_bytes
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.source_catalog import SOURCE_BY_ID
    from common.http_fetch import fetch_bytes

URL = os.getenv("RENFE_GTFS_URL", SOURCE_BY_ID["renfe_gtfs_static"]["url"])
ORIGIN_NAME = "Madrid-Puerta de Atocha-Almudena Grandes"
DESTINATION_NAME = "Sevilla-Santa Justa"


def _rows(archive, name):
    with archive.open(name) as stream:
        for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig")):
            yield {k.strip(): v.strip() for k, v in row.items()}


def parse_gtfs(content):
    archive = zipfile.ZipFile(io.BytesIO(content))
    stops = {r["stop_id"]: r for r in _rows(archive, "stops.txt")}
    origins = {
        k
        for k, v in stops.items()
        if v["stop_name"].casefold() == ORIGIN_NAME.casefold()
    }
    destinations = {
        k
        for k, v in stops.items()
        if v["stop_name"].casefold() == DESTINATION_NAME.casefold()
    }
    if not origins or not destinations:
        raise ValueError("Madrid/Sevilla stops missing from GTFS")
    endpoint_positions = {}
    for r in _rows(archive, "stop_times.txt"):
        sid = r["stop_id"]
        if sid in origins | destinations:
            endpoint_positions.setdefault(r["trip_id"], []).append(
                (int(r["stop_sequence"]), sid)
            )
    candidates = {}
    for trip, positions in endpoint_positions.items():
        origins_here = [i for i, s in positions if s in origins]
        destinations_here = [i for i, s in positions if s in destinations]
        if (
            origins_here
            and destinations_here
            and min(origins_here) < min(destinations_here)
        ):
            candidates[trip] = (min(origins_here), min(destinations_here))
    trip_meta = {
        r["trip_id"]: r
        for r in _rows(archive, "trips.txt")
        if r["trip_id"] in candidates
    }
    trip_stops = {trip: [] for trip in candidates}
    for r in _rows(archive, "stop_times.txt"):
        trip = r["trip_id"]
        if trip in candidates:
            trip_stops[trip].append((int(r["stop_sequence"]), r["stop_id"]))
    route_ids = set()
    station_ids = set()
    variants = {}
    for trip, (start_seq, end_seq) in candidates.items():
        ordered = sorted(
            (seq, sid) for seq, sid in trip_stops[trip] if start_seq <= seq <= end_seq
        )
        station_ids.update(sid for _, sid in ordered)
        route_ids.add(trip)
        key = "|".join(sid for _, sid in ordered)
        variants[key] = [sid for _, sid in ordered]
    stations = []
    for sid in station_ids:
        s = stops[sid]
        try:
            lat, lon = float(s["stop_lat"]), float(s["stop_lon"])
        except (ValueError, KeyError):
            continue
        stations.append(
            {"stop_id": sid, "name": s["stop_name"], "lat": lat, "lon": lon}
        )
    station_by_id = {s["stop_id"]: s for s in stations}
    station_variants = [
        [station_by_id[sid] for sid in variant if sid in station_by_id]
        for variant in variants.values()
    ]
    return {
        "trip_ids": route_ids,
        "stations": sorted(stations, key=lambda x: (x["lon"], x["lat"])),
        "station_variants": station_variants,
    }


def fetch_with_meta():
    content, metadata = fetch_bytes(URL, accept="application/zip", timeout=30)
    return parse_gtfs(content), metadata


def fetch():
    return fetch_with_meta()[0]


def export_static(archive_path, out_path):
    with open(archive_path, "rb") as f:
        data = parse_gtfs(f.read())
    result = {
        "route_id": "MAD-SEV",
        "attribution": "Renfe Datos Abiertos · GTFS CC BY 4.0",
        "stations": data["stations"],
        "station_variants": data["station_variants"],
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    return len(data["trip_ids"]), len(data["stations"])
