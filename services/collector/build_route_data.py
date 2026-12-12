"""Extract a small official track context around the Madrid-Seville corridor."""

import json
from pathlib import Path
from pipeline import CORRIDOR, distance_to_segment_km

ROOT = Path(__file__).resolve().parents[2]
source = ROOT / "frontend/data/rail_network.geojson"
target = ROOT / "services/web/data/madrid_sevilla_context.geojson"
data = json.loads(source.read_text())
stations = []
tracks = []
waypoint_names = (
    "Madrid-P. de Atocha",
    "Ciudad Real",
    "Puertollano",
    "Villanueva de Córdoba",
    "Estación de Córdoba",
    "Sevilla-Santa Justa",
)
for f in data["features"]:
    p = f.get("properties", {})
    g = f.get("geometry") or {}
    if p.get("kind") == "station" and any(
        n.lower() in p.get("name", "").lower() for n in waypoint_names
    ):
        stations.append(f)
    if p.get("kind") != "rail" or g.get("type") != "LineString":
        continue
    coords = g.get("coordinates", [])
    if any(
        distance_to_segment_km(xy, a, b) <= 1.2
        for xy in coords
        for a, b in zip(CORRIDOR, CORRIDOR[1:])
    ):
        tracks.append(f)
features = []
for f in tracks + stations:
    f = dict(f)
    f["properties"] = {**f.get("properties", {}), "route_scope": "candidate_corridor"}
    features.append(f)
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(
    json.dumps(
        {
            "type": "FeatureCollection",
            "name": "Madrid-Sevilla official infrastructure context; corridor filtered, not a confirmed itinerary",
            "features": features,
        },
        separators=(",", ":"),
    )
)
print(
    f"{len(tracks)} track context features; {len(stations)} station features; {target.stat().st_size} bytes"
)
