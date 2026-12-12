"""Deterministic, read-only AVE analysis shared by the API and Jupyter notebook."""

from __future__ import annotations

from datetime import datetime, timezone
import math


def _time(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def haversine_km(lat1, lon1, lat2, lon2):
    phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lon2) - float(lon1))
    value = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(value)))


def derive_speeds(samples, *, minimum_window_seconds=45, maximum_window_seconds=1800):
    """Estimate ground speed from distinct timestamped Renfe GPS positions."""
    grouped = {}
    for sample in samples:
        train_id = str(sample.get("train_id") or sample.get("id") or "")
        observed = _time(sample.get("observed_at") or sample.get("captured_at"))
        try:
            lat, lon = float(sample["lat"]), float(sample["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not train_id or observed is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        grouped.setdefault(train_id, []).append((observed, lat, lon))

    speeds = {}
    for train_id, positions in grouped.items():
        positions.sort(key=lambda point: point[0])
        distinct = []
        for point in positions:
            if not distinct or point[0] > distinct[-1][0]:
                distinct.append(point)
        if len(distinct) < 2:
            speeds[train_id] = None
            continue
        latest = distinct[-1]
        earlier = [
            point for point in distinct[:-1]
            if minimum_window_seconds <= (latest[0] - point[0]).total_seconds() <= maximum_window_seconds
        ]
        if not earlier:
            speeds[train_id] = None
            continue
        previous = earlier[0]
        seconds = (latest[0] - previous[0]).total_seconds()
        distance = haversine_km(previous[1], previous[2], latest[1], latest[2])
        speed = distance * 3600 / seconds
        if not math.isfinite(speed) or speed > 500:
            speeds[train_id] = None
            continue
        speeds[train_id] = {
            "speed_kmh": round(speed, 1),
            "window_seconds": round(seconds),
            "distance_km": round(distance, 3),
            "from": previous[0].isoformat(),
            "to": latest[0].isoformat(),
            "method": "GPS displacement / elapsed time",
        }
    return speeds


def _velocity(speed_kmh, bearing_deg):
    if speed_kmh is None or bearing_deg is None:
        return None
    radians = math.radians(float(bearing_deg))
    speed = float(speed_kmh)
    return speed * math.sin(radians), speed * math.cos(radians)  # east, north km/h


def _closing_speed(a, b):
    va = _velocity(a.get("speed_kmh"), a.get("heading_deg"))
    vb = _velocity(b.get("speed_kmh"), b.get("heading_deg"))
    if va is None or vb is None:
        return None
    lat = math.radians((float(a["lat"]) + float(b["lat"])) / 2)
    east = (float(b["lon"]) - float(a["lon"])) * 111.32 * math.cos(lat)
    north = (float(b["lat"]) - float(a["lat"])) * 111.32
    length = math.hypot(east, north)
    if length <= 1e-6:
        return None
    ux, uy = east / length, north / length
    return round(-((vb[0] - va[0]) * ux + (vb[1] - va[1]) * uy), 1)


def prepare_incidents(rows):
    """Expose Trenalia/ADIF fault fields with source labels and usable coordinates."""
    prepared = []
    for row in rows:
        raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
        attrs = raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {}
        item = {
            "id": row.get("id"),
            "source": "ADIF · aviso público vía Trenalia",
            "title": row.get("title"),
            "detail": row.get("detail"),
            "lat": row.get("lat"),
            "lon": row.get("lon"),
            "observed_at": row.get("captured"),
            "cause": attrs.get("cause"),
            "effect": attrs.get("effect"),
            "line": attrs.get("line"),
            "regions": attrs.get("regions", []),
            "segment": attrs.get("segment"),
            "source_record": attrs.get("source"),
            "url": attrs.get("url"),
        }
        svc = attrs.get("svc") if isinstance(attrs.get("svc"), dict) else {}
        if item["lat"] is None or item["lon"] is None:
            stations = svc.get("stations", [])
            if stations and isinstance(stations[0], dict):
                item["lat"] = stations[0].get("lat")
                item["lon"] = stations[0].get("lon")
        if not item["cause"]:
            item["cause"] = svc.get("cause") or attrs.get("type")
        if not item["effect"]:
            item["effect"] = svc.get("effect")
        if not item["line"]:
            item["line"] = svc.get("lines") or svc.get("segments")
        if not item["url"]:
            item["url"] = svc.get("url")
        prepared.append(item)
    return prepared


def analyze_ave(trains, incidents=()):
    """Return transparent fleet, speed, proximity and fault-candidate evidence."""
    trains = [dict(train) for train in trains if train.get("lat") is not None and train.get("lon") is not None]
    speeds = [train.get("speed_kmh") for train in trains if train.get("speed_kmh") is not None]
    pairs = []
    for index, first in enumerate(trains):
        for second in trains[index + 1:]:
            distance = haversine_km(first["lat"], first["lon"], second["lat"], second["lon"])
            if distance > 10:
                continue
            pairs.append({
                "trains": [str(first.get("id", "")), str(second.get("id", ""))],
                "separation_km": round(distance, 2),
                "speed_a_kmh": first.get("speed_kmh"),
                "speed_b_kmh": second.get("speed_kmh"),
                "closing_speed_kmh": _closing_speed(first, second),
                "track_a": (first.get("nearest_track") or {}).get("segment"),
                "track_b": (second.get("nearest_track") or {}).get("segment"),
                "same_track_confirmed": False,
                "interpretation": "Proximidad geográfica; no confirma vía compartida ni riesgo.",
            })
    pairs.sort(key=lambda row: row["separation_km"])

    candidates = []
    for incident in incidents:
        item = dict(incident)
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
        except (KeyError, TypeError, ValueError):
            item["nearest_ave_train"] = None
            item["distance_to_ave_km"] = None
            item["link_status"] = "sin coordenadas para vincular"
            candidates.append(item)
            continue
        closest = min(
            ((haversine_km(lat, lon, train["lat"], train["lon"]), train) for train in trains),
            default=(None, None), key=lambda pair: pair[0] if pair[0] is not None else float("inf"),
        )
        distance, train = closest
        item["nearest_ave_train"] = str(train.get("id")) if train else None
        item["distance_to_ave_km"] = round(distance, 1) if distance is not None else None
        item["link_status"] = "cercana a posición AVE; relación no confirmada" if distance is not None and distance <= 20 else "incidencia ADIF/Trenalia sin vínculo espacial actual"
        candidates.append(item)

    return {
        "scope": "Renfe AVE / AVE TGV solamente",
        "train_count": len(trains),
        "speed_coverage": f"{len(speeds)}/{len(trains)} posiciones con velocidad estimable",
        "speed_summary_kmh": {
            "min": round(min(speeds), 1) if speeds else None,
            "median": round(sorted(speeds)[len(speeds) // 2], 1) if speeds else None,
            "max": round(max(speeds), 1) if speeds else None,
        },
        "nearby_pairs": pairs,
        "incident_candidates": candidates,
        "limitations": [
            "La velocidad es distancia GPS entre capturas y no velocidad instrumental del tren.",
            "La proximidad no acredita misma vía, sentido, alcance de una avería ni riesgo.",
            "Solo se incluyen avisos identificados explícitamente como ADIF; su vínculo espacial con un AVE sigue sin confirmar.",
            "La fuente importada no aporta un inventario completo de averías de trenes AVE ni identifica sistemáticamente el elemento averiado.",
        ],
    }


def select_focus(report, focus):
    fields = {
        "fleet": ("scope", "train_count", "speed_coverage", "speed_summary_kmh", "limitations"),
        "speed": ("scope", "speed_coverage", "speed_summary_kmh", "limitations"),
        "proximity": ("scope", "nearby_pairs", "limitations"),
        "incidents": ("scope", "incident_candidates", "limitations"),
        "all": tuple(report),
    }
    if focus not in fields:
        focus = "all"
    return {"focus": focus, **{key: report[key] for key in fields[focus]}}
