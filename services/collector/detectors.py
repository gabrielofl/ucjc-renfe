"""Deterministic anomaly detection. Each rule maps to a criterion documented in
seed/manuals/ (e.g. CR-RET-01), so the assistant can retrieve and cite the criterion
that produced an alert. Pure functions: easy to unit test.
"""

from __future__ import annotations

import statistics

from services.common.geo import haversine_km

# Thresholds (minutes / km). Documented in seed/manuals/01..03 — keep both in sync.
DELAY_WARNING = 15
DELAY_CRITICAL = 30
DELAY_GROWTH = 5           # minutes gained inside the history window
ZSCORE = 2.5
INCIDENT_IMPACT_KM = 10      # trains this close to an incident count as affected
INCIDENT_MIN_SEVERITY = 2  # Trenalia svc.severity: 0 info … 3 suspension/works
INCIDENT_MULTI = 2         # trains affected -> warning
INCIDENT_CRITICAL = 4
PROXIMITY_KM = 2.0          # CR-PRX-01: a data-quality alert. The wider 10 km listing is analysis/risk.py (PAIR_KM)


def _alert(rule, criterion, level, title, detail, train_ids=(), incident_id=None, key=None):
    return {
        "id": f"{rule}:{key or '-'.join(sorted(train_ids)) or incident_id}",
        "rule": rule, "criterion": criterion, "level": level,
        "title": title, "detail": detail,
        "train_ids": sorted(train_ids), "incident_id": incident_id,
    }


def delay_threshold(trains: list[dict]) -> list[dict]:
    out = []
    for t in trains:
        d = t.get("delay_min")
        if d is None or d < DELAY_WARNING:
            continue
        level = "critical" if d >= DELAY_CRITICAL else "warning"
        out.append(_alert(
            "delay", "CR-RET-01", level, f"{t['id']} acumula {d} min de retraso",
            f"{t.get('origin', '?')} → {t.get('destination', '?')}; próxima: {t.get('next_station') or 'n/d'}.",
            [t["id"]],
        ))
    return out


def delay_growth(trains: list[dict], histories: dict[str, list[dict]]) -> list[dict]:
    """Delay that keeps growing = propagating, not a one-off."""
    out = []
    for t in trains:
        # Early running counts as 0: going from 5 min early to on time is not a delay that grows.
        samples = [max(0, s["delay_min"]) for s in histories.get(t["id"], []) if s.get("delay_min") is not None]
        if len(samples) < 3:
            continue
        growth = samples[-1] - min(samples)
        non_decreasing = all(b >= a for a, b in zip(samples, samples[1:], strict=False))  # consecutive pairs
        if growth >= DELAY_GROWTH and non_decreasing:
            out.append(_alert(
                "delay_growth", "CR-RET-02", "warning",
                f"Retraso creciente en {t['id']} (+{growth} min)",
                f"El retraso ha pasado de {min(samples)} a {samples[-1]} min en {len(samples)} "
                "muestras consecutivas: posible propagación.",
                [t["id"]],
            ))
    return out


def delay_outliers(trains: list[dict]) -> list[dict]:
    """Delay that is statistically unusual compared with the rest of the fleet now."""
    delays = [t["delay_min"] for t in trains if t.get("delay_min") is not None]
    if len(delays) < 8:
        return []
    mean, sd = statistics.mean(delays), statistics.pstdev(delays)
    if sd == 0:
        return []
    out = []
    for t in trains:
        d = t.get("delay_min")
        if d is not None and d >= 10 and (d - mean) / sd >= ZSCORE:
            out.append(_alert(
                "delay_outlier", "CR-RET-03", "info",
                f"Retraso anómalo respecto a la flota: {t['id']}",
                f"{d} min frente a una media de {mean:.1f} min (z={(d - mean) / sd:.1f}).",
                [t["id"]],
            ))
    return out


def incident_impact(trains: list[dict], incidents: list[dict]) -> list[dict]:
    """One alert per incident LOCATION: several notices about the same works are merged."""
    groups: dict[tuple, list[dict]] = {}
    for inc in incidents:
        # Low severities are informative notices (e.g. a lift out of service): not a service impact.
        if inc.get("lat") is None or (inc.get("severity") is not None and inc["severity"] < INCIDENT_MIN_SEVERITY):
            continue
        groups.setdefault((round(inc["lat"], 3), round(inc["lon"], 3)), []).append(inc)
    out = []
    for (lat, lon), incs in groups.items():
        affected = [t["id"] for t in trains if haversine_km(lat, lon, t["lat"], t["lon"]) <= INCIDENT_IMPACT_KM]
        if len(affected) < INCIDENT_MULTI:
            continue
        first = max(incs, key=lambda i: len(i.get("detail") or ""))
        extra = len(incs) - 1
        more = f" (y {extra} aviso{'s' if extra > 1 else ''} más)" if extra else ""
        out.append(_alert(
            "incident_multi", "CR-INC-01", "critical" if len(affected) >= INCIDENT_CRITICAL else "warning",
            f"{first['title'][:70]}{more}: {len(affected)} trenes en el entorno",
            f"{(first.get('detail') or '')[:180].rstrip('. ')}. Trenes a ≤{INCIDENT_IMPACT_KM} km: {', '.join(affected)}.",
            affected, incident_id=first["id"], key=f"{lat},{lon}",
        ))
    return out


STATION_RADIUS_KM = 1.5


def proximity(trains: list[dict], station_km=None) -> list[dict]:
    """Two reported positions very close outside a station: a DATA check, never a safety assessment.
    `station_km(lat, lon)` returns the distance to the nearest seed station (trains at stations are normal)."""
    out = []
    for i, a in enumerate(trains):
        for b in trains[i + 1:]:
            km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
            if km <= PROXIMITY_KM and station_km and station_km(a["lat"], a["lon"]) <= STATION_RADIUS_KM:
                continue
            if km <= PROXIMITY_KM:
                out.append(_alert(
                    "proximity", "CR-PRX-01", "info",
                    f"Posiciones próximas: {a['id']} y {b['id']}",
                    f"Separación aparente {km:.2f} km. Verificar calidad del dato; "
                    "no implica vía compartida ni riesgo.",
                    [a["id"], b["id"]],
                ))
    return out


def stale_data(source: str, errors: dict[str, str], trains: list[dict]) -> list[dict]:
    if source == "live" and not trains:
        return [_alert("data", "CR-DAT-01", "warning", "Sin posiciones de trenes",
                       "La fuente en vivo no devolvió trenes: " + "; ".join(errors.values()),
                       key="no-trains")]
    if errors:
        return [_alert("data", "CR-DAT-01", "info", "Fuente de datos degradada",
                       "; ".join(f"{k}: {v}" for k, v in errors.items()), key="source-errors")]
    return []


def detect_all(trains, incidents, histories, source="live", errors=None, station_km=None) -> list[dict]:
    alerts = [
        *delay_threshold(trains),
        *delay_growth(trains, histories),
        *delay_outliers(trains),
        *incident_impact(trains, incidents),
        *proximity(trains, station_km),
        *stale_data(source, errors or {}, trains),
    ]
    return list({a["id"]: a for a in alerts}.values())
