"""Small cached adapter for the public train and route feeds used by trenes.pro."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from threading import RLock
from datetime import datetime, timezone

SERVICES_DIR = Path(__file__).resolve().parents[1] / "services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

from common.http_fetch import FetchError, fetch_json

BASE_URL = "https://trenes.pro"
_LOCK = RLock()
_CACHE: dict[str, tuple[float, object, dict]] = {}


def _feed(name: str, ttl: int):
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(name)
        if cached and cached[0] > now:
            return cached[1], cached[2], False
        try:
            payload, metadata = fetch_json(
                f"{BASE_URL}/api/{name}",
                timeout=12,
                max_attempts=2,
                base_delay=0.25,
                max_delay=1,
            )
            _CACHE[name] = (time.monotonic() + ttl, payload, metadata)
            return payload, metadata, False
        except FetchError:
            if cached:
                return cached[1], cached[2], True
            raise


def ave_map():
    """Return current Renfe AVE positions paired with their published route shapes."""
    fleet, fleet_meta, fleet_stale = _feed("flota", 12)
    routes, route_meta, route_stale = _feed("rutas", 300)
    stations, stations_meta, stations_stale = _feed("estaciones", 3600)
    station_names = {
        _station_code(feature.get("properties", {}).get("CODIGO")): feature.get(
            "properties", {}
        ).get("NOMBRE", "")
        for feature in stations.get("features", [])
    }
    route_by_train = {
        str(route.get("idTren")): route for route in routes.get("trenes", [])
    }
    trains = []
    for item in fleet.get("trenes", []):
        try:
            product_code = int(item.get("codProduct"))
            lat, lon = float(item["latitud"]), float(item["longitud"])
        except (TypeError, ValueError, KeyError):
            continue
        # Renfe product codes 2 and 25 are AVE and AVE TGV.
        if product_code not in (2, 25):
            continue
        train_id = str(item.get("codComercial") or "")
        route = route_by_train.get(train_id)
        sequence = route.get("secuencia", []) if route else []
        if not train_id or len(sequence) < 2:
            continue
        points_by_code = {
            _station_code(point.get("c")): point
            for point in sequence
            if point.get("c") is not None
        }
        stops = []
        for stop in route.get("estaciones", []):
            code = _station_code(stop.get("p"))
            point = points_by_code.get(code)
            if point:
                stops.append(
                    {
                        "code": code,
                        "lat": point["lat"],
                        "lon": point["lon"],
                        "name": station_names.get(code, ""),
                        "arrival": stop.get("h"),
                        "departure": stop.get("hs"),
                    }
                )
        next_station_code = _station_code(item.get("codEstSig"))
        next_station_stop = next(
            (stop for stop in stops if stop["code"] == next_station_code), None
        )
        trains.append(
            {
                "id": train_id,
                "lat": lat,
                "lon": lon,
                "delay": _integer(item.get("ultRetraso")),
                "origin": str(item.get("codOrigen") or ""),
                "destination": str(item.get("codDestino") or ""),
                "next_station": str(item.get("codEstSig") or ""),
                "origin_name": station_names.get(_station_code(item.get("codOrigen")), ""),
                "destination_name": station_names.get(_station_code(item.get("codDestino")), ""),
                "next_station_name": station_names.get(next_station_code, ""),
                "next_station_lat": next_station_stop["lat"] if next_station_stop else None,
                "next_station_lon": next_station_stop["lon"] if next_station_stop else None,
                "heading_deg": _bearing(
                    lat, lon, next_station_stop["lat"], next_station_stop["lon"]
                ) if next_station_stop else None,
                "next_arrival": str(item.get("horaLlegadaSigEst") or ""),
                "vehicle": str(item.get("mat") or ""),
                "captured_at": item.get("time"),
                "route": {
                    "sequence": sequence,
                    "stops": stops,
                    "origin_name": station_names.get(_station_code(item.get("codOrigen")), ""),
                    "destination_name": station_names.get(_station_code(item.get("codDestino")), ""),
                },
            }
        )
    try:
        from . import db
        from ai.ave_analysis import derive_speeds

        samples = []
        for train in trains:
            observed = _timestamp(train.get("captured_at")) or _timestamp(
                fleet.get("fechaActualizacion")
            )
            if not observed:
                continue
            train["captured_at"] = observed
            samples.append({
                "train_id": train["id"],
                "observed_at": observed,
                "lat": train["lat"],
                "lon": train["lon"],
                "delay_minutes": train["delay"],
                "origin": train["origin_name"],
                "destination": train["destination_name"],
                "next_station": train["next_station_name"],
            })
        db.save_ave_positions(samples)
        history = db.ave_position_history([train["id"] for train in trains], minutes=45)
        speeds = derive_speeds(history)
        for train in trains:
            speed = speeds.get(train["id"])
            train["speed_kmh"] = speed.get("speed_kmh") if speed else None
            train["speed_window_seconds"] = speed.get("window_seconds") if speed else None
            train["speed_method"] = speed.get("method") if speed else "pendiente de posiciones sucesivas"
    except Exception:
        for train in trains:
            train["speed_kmh"] = None
            train["speed_window_seconds"] = None
            train["speed_method"] = "histórico de posiciones no disponible"
    route_shapes = [
        {"train_id": train["id"], "route": train["route"]}
        for train in trains if len(train.get("route", {}).get("sequence", [])) >= 2
    ]
    try:
        from . import db

        db.save_ave_routes(route_shapes)
        saved_routes = db.ave_routes()
    except Exception:
        saved_routes = [
            {"id": item["train_id"], **item["route"]} for item in route_shapes
        ]
    try:
        from .network_data import nearest_track

        for train in trains:
            train["nearest_track"] = nearest_track(train["lat"], train["lon"])
    except (OSError, ValueError, KeyError, TypeError):
        for train in trains:
            train["nearest_track"] = None
    return {
        "trains": trains,
        "routes": saved_routes,
        "updated_at": fleet.get("fechaActualizacion"),
        "stale": fleet_stale or route_stale or stations_stale,
        "source": "trenes.pro · Renfe Data",
        "fetch": {
            "fleet": fleet_meta,
            "routes": route_meta,
            "stations": stations_meta,
        },
    }


def sample_ave_positions(stop_event, interval_seconds=15):
    """Keep AVE position history for deterministic speed estimates, even without UI clients."""
    while not stop_event.is_set():
        try:
            ave_map()
        except Exception as error:
            # Sampling is best effort; the API continues serving other endpoints.
            print(f"Captura AVE no disponible: {type(error).__name__}")
        stop_event.wait(interval_seconds)


def _integer(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bearing(lat1, lon1, lat2, lon2):
    import math

    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta = math.radians(lon2 - lon1)
    y = math.sin(delta) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def _station_code(value):
    if value is None:
        return ""
    code = str(value).strip()
    return code.zfill(5) if code.isdigit() and len(code) < 5 else code


def _timestamp(value):
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromtimestamp(float(value), timezone.utc)
        return parsed.isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            return None
