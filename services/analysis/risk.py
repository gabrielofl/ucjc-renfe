"""Deterministic, read-only risk analysis of the high-speed fleet.

Shared by the agent tool `risk_analysis` and notebooks/analisis_riesgos_ave.ipynb: the code computes the
evidence, the language model only explains it. Nothing here decides that a risk exists: proximity, speed and
incident links are descriptive signals with explicit limitations.

Only trains with an observed position (Renfe GPS) take part. Ouigo/Iryo positions are estimated from the
timetable, so using them for proximity or speed would produce false positives; they are only counted.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime

from services.common.geo import haversine_km

PAIR_KM = 10          # trains closer than this are listed as a nearby pair (context, not an alert; see CR-PRX-01)
INCIDENT_LINK_KM = 20 # an incident closer than this to a train is a spatial candidate, not a confirmed link
MAX_SPEED_KMH = 360   # above the fastest Spanish line speed: GPS jump, not a real speed


def _time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def bearing_deg(lat1, lon1, lat2, lon2) -> float:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def derive_speeds(samples, min_window_s: int = 45, max_window_s: int = 1800) -> dict[str, dict | None]:
    """Ground speed and heading from two GPS positions of the same train (the latest and the oldest one
    inside the window). Positions are only stored when they change, so repeated samples are ignored."""
    by_train: dict[str, list] = {}
    for s in samples:
        t = _time(s.get("observed_at"))
        if t is None or s.get("lat") is None or s.get("lon") is None:
            continue
        by_train.setdefault(str(s["train_id"]), []).append((t, float(s["lat"]), float(s["lon"])))
    out: dict[str, dict | None] = {}
    for tid, points in by_train.items():
        points.sort()
        latest = points[-1]
        earlier = [p for p in points[:-1] if min_window_s <= (latest[0] - p[0]).total_seconds() <= max_window_s]
        if not earlier:
            out[tid] = None
            continue
        first = earlier[0]
        seconds = (latest[0] - first[0]).total_seconds()
        km = haversine_km(first[1], first[2], latest[1], latest[2])
        speed = km * 3600 / seconds
        if not math.isfinite(speed) or speed > MAX_SPEED_KMH:
            out[tid] = None
            continue
        out[tid] = {"speed_kmh": round(speed, 1), "heading_deg": round(bearing_deg(first[1], first[2], latest[1], latest[2])),
                    "window_s": round(seconds), "distance_km": round(km, 2),
                    "method": "desplazamiento GPS / tiempo entre capturas"}
    return out


def _velocity(speed, heading):
    if speed is None or heading is None:
        return None
    r = math.radians(heading)
    return speed * math.sin(r), speed * math.cos(r)  # east, north (km/h)


def closing_speed(a: dict, b: dict) -> float | None:
    """Positive = the two trains are getting closer (km/h along the line joining them)."""
    va, vb = _velocity(a.get("speed_kmh"), a.get("heading_deg")), _velocity(b.get("speed_kmh"), b.get("heading_deg"))
    if va is None or vb is None:
        return None
    lat = math.radians((a["lat"] + b["lat"]) / 2)
    east, north = (b["lon"] - a["lon"]) * 111.32 * math.cos(lat), (b["lat"] - a["lat"]) * 110.57
    length = math.hypot(east, north)
    if length < 1e-6:
        return None
    return round(-((vb[0] - va[0]) * east / length + (vb[1] - va[1]) * north / length), 1)


def analyze(trains: list[dict], incidents: list[dict], speeds: dict[str, dict | None]) -> dict:
    observed = [dict(t) for t in trains if not t.get("estimated") and t.get("lat") is not None]
    for t in observed:
        t.update(speeds.get(str(t["id"])) or {"speed_kmh": None, "heading_deg": None})
    known = [t["speed_kmh"] for t in observed if t["speed_kmh"] is not None]

    pairs = []
    for i, a in enumerate(observed):
        for b in observed[i + 1:]:
            km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
            if km <= PAIR_KM:
                pairs.append({"trenes": [a["id"], b["id"]], "separacion_km": round(km, 2),
                              "velocidades_kmh": [a["speed_kmh"], b["speed_kmh"]],
                              "velocidad_de_acercamiento_kmh": closing_speed(a, b),
                              "misma_via_confirmada": False})
    pairs.sort(key=lambda p: p["separacion_km"])

    links = []
    for inc in incidents:
        if inc.get("lat") is None or not observed:
            links.append({"incidencia": inc["title"], "tren_mas_cercano": None, "distancia_km": None,
                          "vinculo": "sin coordenadas para vincular"})
            continue
        km, t = min((haversine_km(inc["lat"], inc["lon"], t["lat"], t["lon"]), t) for t in observed)
        links.append({"incidencia": inc["title"], "tren_mas_cercano": t["id"], "retraso_tren_min": t.get("delay_min"),
                      "distancia_km": round(km, 1),
                      "vinculo": "cercana a un tren; relación no confirmada" if km <= INCIDENT_LINK_KM
                      else "sin tren cerca"})

    delayed = sorted((t for t in observed if (t.get("delay_min") or 0) >= 15), key=lambda t: -t["delay_min"])
    return {
        "alcance": "Trenes de alta velocidad con posición observada (Renfe AVE, AVLO, Avant)",
        "trenes_observados": len(observed),
        "trenes_estimados_excluidos": sum(1 for t in trains if t.get("estimated")),
        "cobertura_velocidad": f"{len(known)}/{len(observed)} trenes con velocidad estimable",
        "velocidad_kmh": {"min": min(known), "mediana": sorted(known)[len(known) // 2], "max": max(known)} if known else None,
        "parejas_cercanas": pairs,
        "incidencias_y_trenes": links,
        "retrasos_15_min": [{"tren": t["id"], "retraso_min": t["delay_min"], "velocidad_kmh": t["speed_kmh"],
                             "trayecto": f"{t.get('origin', '')} → {t.get('destination', '')}"} for t in delayed],
        "limitaciones": [
            "La velocidad es la distancia GPS entre capturas dividida por el tiempo, no la del equipo del tren.",
            "La proximidad no acredita misma vía ni sentido: en doble vía dos trenes se cruzan a pocos metros; "
            "a 0 km suelen ser dos trenes en la misma estación o dos composiciones acopladas.",
            "El vínculo incidencia-tren es solo espacial; el aviso puede afectar a otro servicio.",
            "Ouigo e Iryo no publican posición ni retraso: no entran en el análisis.",
        ],
    }


FOCUS = {
    "flota": ("alcance", "trenes_observados", "trenes_estimados_excluidos", "cobertura_velocidad", "velocidad_kmh"),
    "proximidad": ("alcance", "parejas_cercanas"),
    "incidencias": ("alcance", "incidencias_y_trenes"),
    "retrasos": ("alcance", "retrasos_15_min"),
}


def select_focus(report: dict, focus: str = "todo", train_ids=(), limit: int = 5) -> dict:
    """The allowlisted views the agent can request. With train_ids, keep only rows about those trains."""
    keys = FOCUS.get(focus, tuple(report))
    out = {"foco": focus if focus in FOCUS else "todo", **{k: report[k] for k in keys}}
    ids = {str(t) for t in train_ids or ()}
    if ids:
        if "parejas_cercanas" in out:
            out["parejas_cercanas"] = [p for p in out["parejas_cercanas"] if ids & set(p["trenes"])]
        if "incidencias_y_trenes" in out:
            out["incidencias_y_trenes"] = [x for x in out["incidencias_y_trenes"] if x["tren_mas_cercano"] in ids]
        if "retrasos_15_min" in out:
            out["retrasos_15_min"] = [x for x in out["retrasos_15_min"] if x["tren"] in ids]
    for k in ("parejas_cercanas", "incidencias_y_trenes", "retrasos_15_min"):
        if k in out:
            out[k] = out[k][:limit]
    out["limitaciones"] = report["limitaciones"]
    return out
