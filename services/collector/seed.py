"""Load the bundled seed (high-speed tracks from IGN, high-speed stations from Renfe) into Postgres.

Reloads only when the seed files differ from what is in the tables (counted by features)."""

from __future__ import annotations

import json
import logging

from services.common import config, db

log = logging.getLogger("collector.seed")


def load_seed() -> dict:
    counts = {r["t"]: r["n"] for r in db.query(
        "SELECT 'stations' AS t, count(*) AS n FROM stations UNION ALL SELECT 'tracks', count(*) FROM tracks")}
    stations = json.loads((config.SEED_DIR / "stations.geojson").read_text(encoding="utf-8"))["features"]
    tracks = json.loads((config.SEED_DIR / "tracks.geojson").read_text(encoding="utf-8"))["features"]
    if counts.get("stations") == len(stations) and counts.get("tracks") == len(tracks):
        return {"status": "present", **counts}

    with db.connect() as c, c.cursor() as cur:
        cur.execute("TRUNCATE stations, tracks")
        cur.executemany(
            "INSERT INTO stations(id,name,code,lat,lon) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(f["properties"]["code"], f["properties"]["name"], f["properties"].get("code"),
              f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0]) for f in stations],
        )
        rows = []
        for i, f in enumerate(tracks):
            pts = f["geometry"]["coordinates"]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            gauge = f["properties"].get("gauge_mm")
            rows.append((f"hsl-{i}", min(xs), min(ys), max(xs), max(ys),
                         int(gauge) if str(gauge or "").isdigit() else None,
                         f["properties"].get("electrified"), db.jsonb(pts)))
        cur.executemany(
            """INSERT INTO tracks(id,min_lon,min_lat,max_lon,max_lat,gauge_mm,electrified,coords)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", rows)
    log.info("Seed loaded: %d stations, %d tracks", len(stations), len(tracks))
    return {"status": "loaded", "stations": len(stations), "tracks": len(tracks)}
