"""Pure source-to-canonical transformations shared by notebooks and services."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

from .source_catalog import SOURCE_BY_ID

_CAPTURE_NOW = object()


class NormalizedBatch(list):
    """List of canonical records plus reasons/counts for rejected source rows."""

    def __init__(self, raw_count: int, shape_valid: bool = True):
        super().__init__()
        self.raw_count = raw_count
        self.shape_valid = shape_valid
        self.rejections: dict[str, int] = {}

    def reject(self, reason: str) -> None:
        self.rejections[reason] = self.rejections.get(reason, 0) + 1


def _utc(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
        if number > 0:
            return datetime.fromtimestamp(number, timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            return None
    return None


def _check_time(batch: NormalizedBatch, value: Any) -> None:
    if value not in (None, "") and _utc(value) is None:
        batch.reject("invalid_observed_at")


def _inside(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i, (y, x) in enumerate(ring):
        yj, xj = ring[j]
        if (x > lon) != (xj > lon) and lat < (yj - y) * (lon - x) / (
            xj - x + 1e-15
        ) + y:
            inside = not inside
        j = i
    return inside


def _in_spain(lat: float, lon: float) -> bool:
    mainland = [
        (43.8, -7.1),
        (43.8, -1.75),
        (43.35, -1.6),
        (43.0, -1.2),
        (42.65, -1.0),
        (42.4, 0.0),
        (42.35, 1.7),
        (42.45, 3.3),
        (41.9, 3.2),
        (40.5, 0.5),
        (39.5, 0.0),
        (38.5, -0.7),
        (37.5, -1.5),
        (36.0, -5.6),
        (36.0, -6.5),
        (36.8, -7.5),
        (38.0, -7.5),
        (39.0, -7.1),
        (40.0, -6.8),
        (41.0, -6.7),
        (41.8, -6.3),
        (42.2, -7.0),
        (43.0, -7.5),
    ]
    portugal = [
        (42.15, -6.2),
        (41.9, -6.9),
        (41.8, -7.4),
        (41.5, -7.8),
        (41.2, -8.2),
        (41.0, -8.8),
        (40.5, -8.8),
        (40.0, -8.9),
        (39.5, -9.0),
        (38.7, -9.5),
        (37.0, -9.5),
        (36.9, -7.4),
        (37.5, -7.4),
        (38.0, -7.1),
        (38.5, -7.0),
        (39.0, -7.0),
        (39.5, -6.9),
        (40.0, -6.9),
        (40.5, -6.8),
        (41.0, -6.8),
        (41.5, -6.7),
        (41.9, -6.5),
    ]
    baleares = [(40.1, 0.8), (39.7, 0.8), (38.6, 1.0), (38.6, 4.5), (40.1, 4.5)]
    canarias = [(29.5, -18.5), (27.5, -18.5), (27.5, -13.0), (29.5, -13.0)]
    islands = (
        _inside(lat, lon, baleares)
        or _inside(lat, lon, canarias)
        or (35.8 <= lat <= 36.3 and -5.5 <= lon <= -5.0)
        or (35.1 <= lat <= 35.95 and -5.4 <= lon <= -2.9)
    )
    return (_inside(lat, lon, mainland) and not _inside(lat, lon, portugal)) or islands


def _raw_items(payload: Any, keys: tuple[str, ...]) -> tuple[list[Any], bool]:
    if isinstance(payload, list):
        return payload, True
    if not isinstance(payload, dict):
        return [], False
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value, True
    return [], False


def _base(
    source_id: str,
    record_type: str,
    entity_id: Any,
    captured_at: str,
    observed_at: Any,
    run_id: str,
    batch: NormalizedBatch | None = None,
) -> dict:
    source = SOURCE_BY_ID[source_id]
    source_entity_id = str(entity_id)[:200] if entity_id not in (None, "") else None
    observed = _utc(observed_at)
    base = {
        "schema_version": "1.0",
        "record_id": "",
        "run_id": run_id,
        "source_id": source_id,
        "source_attribution": source["attribution"],
        "source_license": source["license"],
        "record_type": record_type,
        "source_entity_id": source_entity_id,
        "observed_at": observed,
        "captured_at": _utc(captured_at),
        "train_id": None,
        "trip_id": None,
        "route_id": None,
        "lat": None,
        "lon": None,
        "delay_minutes": None,
        "status": None,
        "title": None,
        "detail": None,
        "product": None,
        "origin": None,
        "destination": None,
        "next_stop": None,
        "geometry": None,
        "attributes": {},
    }
    return base


def _finish(row: dict) -> dict:
    identity = {
        key: value
        for key, value in row.items()
        if key not in ("record_id", "run_id", "captured_at")
    }
    packed = json.dumps(
        identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    row["record_id"] = hashlib.sha256(packed.encode("utf-8")).hexdigest()
    return row


def _position(item: dict) -> tuple[float, float] | None:
    try:
        lat = float(item.get("latitude", item.get("lat")))
        lon = float(item.get("longitude", item.get("lon")))
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(lat)
        or not math.isfinite(lon)
        or not (-90 <= lat <= 90 and -180 <= lon <= 180)
    ):
        return None
    return lat, lon


def normalize_source(
    source_id: str,
    payload: Any,
    captured_at: str | None | object = _CAPTURE_NOW,
    run_id: str = "manual",
) -> list[dict]:
    """Normalize one supported live feed; absent source values remain null."""
    if source_id not in SOURCE_BY_ID:
        raise ValueError(f"Unknown source: {source_id}")
    if captured_at is _CAPTURE_NOW:
        captured_at = datetime.now(timezone.utc).isoformat()
    batch = NormalizedBatch(0)

    if source_id == "renfe_positions":
        raw_entities, shape_valid = _raw_items(payload, ("entity",))
        shape_valid = shape_valid and isinstance(payload, dict)
        batch.raw_count, batch.shape_valid = len(raw_entities), shape_valid
        header_time = (
            payload.get("header", {}).get("timestamp")
            if isinstance(payload, dict)
            else None
        )
        _check_time(batch, header_time)
        for i, entity in enumerate(raw_entities):
            if not isinstance(entity, dict):
                batch.reject("invalid_entity")
                continue
            vehicle = entity.get("vehicle", {})
            if not isinstance(vehicle, dict):
                batch.reject("invalid_vehicle")
                continue
            pos, trip = vehicle.get("position", {}), vehicle.get("trip", {})
            if not isinstance(pos, dict) or not isinstance(trip, dict):
                batch.reject("invalid_position_or_trip")
                continue
            vehicle_id = vehicle.get("vehicle") or {}
            if not isinstance(vehicle_id, dict):
                vehicle_id = {}
            point = _position(pos)
            if point is None:
                batch.reject("invalid_coordinates")
                continue
            if not _in_spain(*point):
                batch.reject("outside_spain_filter")
                continue
            ident = (
                vehicle_id.get("label") or vehicle_id.get("id") or entity.get("id", i)
            )
            row = _base(
                source_id, "position", ident, captured_at, header_time, run_id, batch
            )
            row.update(
                train_id=str(ident),
                trip_id=str(trip.get("tripId") or "") or None,
                route_id=str(trip.get("routeId") or "") or None,
                lat=point[0],
                lon=point[1],
                status=str(vehicle.get("currentStatus") or "") or None,
                next_stop=str(vehicle.get("stopId") or "") or None,
                product="Renfe AV/Larga/Media",
            )
            if not row["source_entity_id"]:
                batch.reject("missing_entity_id")
            batch.append(_finish(row))

    elif source_id in ("radar_fleet", "trenalia_trains"):
        raw_items, shape_valid = _raw_items(payload, ("trains", "data"))
        batch.raw_count, batch.shape_valid = len(raw_items), shape_valid
        for i, item in enumerate(raw_items):
            if not isinstance(item, dict):
                batch.reject("invalid_entity")
                continue
            point = _position(item)
            if point is None:
                batch.reject("invalid_coordinates")
                continue
            if not _in_spain(*point):
                batch.reject("outside_spain_filter")
                continue
            ident = item.get("id", item.get("trainCode", item.get("number", i)))
            _check_time(batch, item.get("timestamp", item.get("observed_at")))
            row = _base(
                source_id,
                "position",
                ident,
                captured_at,
                item.get("timestamp", item.get("observed_at")),
                run_id,
                batch,
            )
            delay = item.get("delayMinutes", item.get("delay"))
            try:
                delay = float(delay) if delay not in (None, "") else None
            except (TypeError, ValueError):
                delay = None
            row.update(
                train_id=str(ident),
                lat=point[0],
                lon=point[1],
                delay_minutes=delay,
                status=str(item.get("status") or "") or None,
                product=str(
                    item.get("productName", item.get("product", item.get("type", "")))
                )
                or None,
                origin=str(item.get("originName", item.get("origin", ""))) or None,
                destination=str(
                    item.get("destinationName", item.get("destination", ""))
                )
                or None,
                next_stop=str(item.get("nextStationName", item.get("next_stop", "")))
                or None,
            )
            batch.append(_finish(row))

    elif source_id == "renfe_updates":
        raw_entities, shape_valid = _raw_items(payload, ("entity",))
        shape_valid = shape_valid and isinstance(payload, dict)
        batch.raw_count, batch.shape_valid = len(raw_entities), shape_valid
        header_time = (
            payload.get("header", {}).get("timestamp")
            if isinstance(payload, dict)
            else None
        )
        _check_time(batch, header_time)
        for i, entity in enumerate(raw_entities):
            if not isinstance(entity, dict):
                batch.reject("invalid_entity")
                continue
            update = entity.get("tripUpdate", {})
            if not isinstance(update, dict):
                batch.reject("invalid_trip_update")
                continue
            trip = update.get("trip", {})
            if not isinstance(trip, dict):
                batch.reject("invalid_trip")
                continue
            ident = trip.get("tripId") or entity.get("id", i)
            row = _base(
                source_id,
                "trip_update",
                ident,
                captured_at,
                update.get("timestamp", header_time),
                run_id,
                batch,
            )
            stops = []
            for stop in update.get("stopTimeUpdate", []):
                normalized = {
                    key: stop.get(key)
                    for key in ("stopId", "stopSequence", "scheduleRelationship")
                    if stop.get(key) is not None
                }
                for event_name in ("arrival", "departure"):
                    event = stop.get(event_name)
                    if isinstance(event, dict):
                        normalized[event_name] = {
                            key: event[key]
                            for key in ("time", "delay", "uncertainty")
                            if event.get(key) is not None
                        }
                stops.append(normalized)
            row.update(
                trip_id=str(trip.get("tripId") or "") or None,
                route_id=str(trip.get("routeId") or "") or None,
                status="trip_update",
                attributes={"stop_time_updates": stops},
            )
            batch.append(_finish(row))

    elif source_id == "renfe_alerts":
        raw_entities, shape_valid = _raw_items(payload, ("entity",))
        shape_valid = shape_valid and isinstance(payload, dict)
        batch.raw_count, batch.shape_valid = len(raw_entities), shape_valid
        header_time = (
            payload.get("header", {}).get("timestamp")
            if isinstance(payload, dict)
            else None
        )
        _check_time(batch, header_time)
        for i, entity in enumerate(raw_entities):
            if not isinstance(entity, dict):
                batch.reject("invalid_entity")
                continue
            alert = entity.get("alert", {})
            if not isinstance(alert, dict):
                batch.reject("invalid_alert")
                continue
            translations = alert.get("descriptionText", {}).get("translation", [])
            detail = next(
                (x.get("text", "") for x in translations if x.get("language") == "es"),
                translations[0].get("text", "") if translations else "",
            )
            ident = entity.get("id", f"alert-{i}")
            row = _base(
                source_id, "incident", ident, captured_at, header_time, run_id, batch
            )
            row.update(
                title=str(ident),
                detail=str(detail) or None,
                attributes={
                    "cause": alert.get("cause"),
                    "effect": alert.get("effect"),
                    "active_period": alert.get("activePeriod", []),
                    "informed_entity": alert.get("informedEntity", []),
                },
            )
            batch.append(_finish(row))

    elif source_id == "trenalia_incidents":
        raw_items, shape_valid = _raw_items(payload, ("incidents", "data"))
        batch.raw_count, batch.shape_valid = len(raw_items), shape_valid
        for i, item in enumerate(raw_items):
            if not isinstance(item, dict):
                batch.reject("invalid_entity")
                continue
            ident = item.get("id", i)
            _check_time(batch, item.get("timestamp", item.get("created_at")))
            point = _position(item)
            svc = item.get("svc") if isinstance(item.get("svc"), dict) else {}
            if point is None:
                location = item.get("location")
                point = _position(location) if isinstance(location, dict) else None
            if point is None:
                for station in svc.get("stations", []):
                    point = _position(station) if isinstance(station, dict) else None
                    if point is not None:
                        break
            row = _base(
                source_id,
                "incident",
                ident,
                captured_at,
                item.get("timestamp", item.get("created_at")),
                run_id,
                batch,
            )
            row.update(
                lat=point[0] if point else None,
                lon=point[1] if point else None,
                title=str(item.get("title", item.get("type", "Incidencia"))),
                detail=str(
                    item.get("text", item.get("description", item.get("message", "")))
                )
                or None,
                status=str(item.get("status") or "") or None,
                attributes={
                    key: item[key]
                    for key in (
                        "type", "location", "line", "start_at", "end_at", "cause",
                        "effect", "level", "regions", "segment", "periods", "svc",
                        "source", "url", "firstSeen",
                    )
                    if item.get(key) is not None
                },
            )
            batch.append(_finish(row))

    elif source_id == "renfe_gtfs_static":
        stations, shape_valid = _raw_items(payload, ("stations",))
        batch.raw_count, batch.shape_valid = len(stations), shape_valid and isinstance(
            payload, dict
        )
        route_id = payload.get("route_id") if isinstance(payload, dict) else None
        for i, station in enumerate(stations):
            if not isinstance(station, dict):
                batch.reject("invalid_station")
                continue
            try:
                lat, lon = float(station["lat"]), float(station["lon"])
            except (KeyError, TypeError, ValueError):
                batch.reject("invalid_coordinates")
                continue
            if not (
                math.isfinite(lat)
                and math.isfinite(lon)
                and -90 <= lat <= 90
                and -180 <= lon <= 180
            ):
                batch.reject("invalid_coordinates")
                continue
            ident = station.get("stop_id", station.get("id", i))
            if not isinstance(payload, dict):
                payload = {}
            row = _base(source_id, "schedule", ident, captured_at, None, run_id, batch)
            row.update(
                route_id=str(route_id or "") or None,
                title=str(station.get("name", "")) or None,
                lat=lat,
                lon=lon,
                geometry={"type": "Point", "coordinates": [lon, lat]},
                attributes={},
            )
            batch.append(_finish(row))

    elif source_id == "cnig_igr_rt":
        features, shape_valid = _raw_items(payload, ("features",))
        batch.raw_count, batch.shape_valid = len(features), shape_valid and isinstance(
            payload, dict
        )
        for i, feature in enumerate(features):
            if not isinstance(feature, dict):
                batch.reject("invalid_feature")
                continue
            geometry = feature.get("geometry")
            if (
                not isinstance(geometry, dict)
                or geometry.get("type")
                not in {
                    "Point",
                    "LineString",
                    "Polygon",
                    "MultiPoint",
                    "MultiLineString",
                    "MultiPolygon",
                }
                or "coordinates" not in geometry
            ):
                batch.reject("invalid_geometry")
                continue
            props = (
                feature.get("properties")
                if isinstance(feature.get("properties"), dict)
                else {}
            )
            ident = feature.get("id", props.get("id", i))
            _check_time(batch, props.get("updated"))
            row = _base(
                source_id,
                "infrastructure",
                ident,
                captured_at,
                props.get("updated"),
                run_id,
                batch,
            )
            point = (
                geometry.get("coordinates") if geometry.get("type") == "Point" else None
            )
            lat = lon = None
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                try:
                    lon, lat = float(point[0]), float(point[1])
                    if not (
                        math.isfinite(lat)
                        and math.isfinite(lon)
                        and -90 <= lat <= 90
                        and -180 <= lon <= 180
                    ):
                        raise ValueError("coordinates out of range")
                except (TypeError, ValueError):
                    batch.reject("invalid_coordinates")
                    continue
            row.update(
                lat=lat,
                lon=lon,
                geometry=geometry,
                title=str(props.get("name", "")) or None,
                attributes={
                    key: value for key, value in props.items() if key != "name"
                },
            )
            batch.append(_finish(row))

    else:
        raise NotImplementedError(f"Normalizer is not implemented for {source_id}")

    return batch
