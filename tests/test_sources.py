"""Data cleaning applied to the live feeds before anything is stored (notebooks/limpieza_datos.ipynb)."""
import io
import json
import os
import zipfile
from datetime import datetime

import httpx
import pytest

from services.collector import cleaning, sources
from services.common import config

SAMPLES = config.ROOT / "notebooks" / "datos_ejemplo"
STATIONS = [{"code": "60000", "name": "Estación de Tren de Madrid-Puerta de Atocha / Metro", "lat": 40.4066, "lon": -3.6914},
            {"code": "51003", "name": "Sevilla-Santa Justa", "lat": 37.3916, "lon": -5.9756}]


@pytest.mark.parametrize("delay, expected", [(None, None), (5, 5), (0, 0), (-15, -15), (-16, None), (-207, None)])
def test_impossible_early_running_is_dropped(delay, expected):
    assert cleaning.retraso_plausible(delay) == expected


@pytest.mark.parametrize("lat, lon, ok", [
    (40.4, -3.7, True),     # Madrid
    (43.36, -8.4, True),    # A Coruña
    (42.7, 2.9, False),     # Perpignan (France)
    (48.8, 2.3, False),     # Paris
    (None, -3.7, False),
])
def test_only_mainland_spain_positions_are_kept(lat, lon, ok):
    assert cleaning.posicion_valida(lat, lon) is ok


def test_types_are_converted_without_failing():
    assert cleaning.a_numero("-1", int) == -1 and cleaning.a_numero("n/d") is None and cleaning.a_numero(None) is None
    assert cleaning.a_fecha_iso(1797180731) == cleaning.a_fecha_iso(1797180731000) == "2026-12-13T16:52:11+00:00"


def test_station_names_are_shortened():
    assert cleaning.nombre_corto("Estación de Tren de Madrid-Puerta de Atocha / Estación de Metro de Atocha") \
        == "Madrid-Puerta de Atocha"


# A tiny Renfe timetable (GTFS) in Renfe's own layout: values padded with spaces. Train 03063 runs
# Madrid -> Córdoba -> Sevilla (variant 1) and has a leg Córdoba -> Sevilla (variant 2); 18014 is not high speed.
DAY = "2026-12-13"
GTFS = {
    "routes.txt": "route_id,route_short_name\nR1  ,AVE   \nR2,MD\n",
    "trips.txt": ("route_id,trip_id,trip_short_name\n"
                  f"R1  ,030631{DAY}  ,03063\nR1,030632{DAY},03063\nR2,180141{DAY},18014\n"),
    "stop_times.txt": ("trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
                       f"030631{DAY},17:00:00,17:00:00,60000,1\n"
                       f"030631{DAY},18:40:00,18:42:00,50500  ,2\n"
                       f"030631{DAY},18:45:00,18:45:00,99999,3\n"
                       f"030631{DAY},19:30:00,19:30:00,51003,4\n"
                       f"030632{DAY},18:40:00,18:42:00,50500,1\n"
                       f"030632{DAY},19:30:00,19:30:00,51003,2\n"),
    "stops.txt": ("stop_id,stop_name,stop_lat,stop_lon\n"
                  "60000,Madrid-Puerta de Atocha,40.4066,-3.6914\n50500,Córdoba,37.8888,-4.7894\n"
                  "99999,Córdoba-Turístico,37.8888,-4.7894\n51003,Sevilla-Santa Justa,37.3916,-5.9756\n"),
}
NOW = 1797181200  # 2026-12-13 18:00 in Madrid (17:00 UTC)


def renfe(trains, now=NOW):
    """Renfe live files (positions, updates) for (number, trip variant, lat, lon, stopId, status, delay s)."""
    positions = {"header": {"timestamp": str(now - 3600)}, "entity": []}  # Renfe's positions header runs 1 h late
    updates = {"header": {"timestamp": str(now)}, "entity": []}
    for number, variant, lat, lon, stop, status, delay in trains:
        trip = f"{number}{variant}{DAY}"
        positions["entity"].append({"vehicle": {"trip": {"tripId": trip}, "vehicle": {"label": number},
                                                "position": {"latitude": lat, "longitude": lon},
                                                "stopId": stop, "currentStatus": status}})
        if delay is not None:
            updates["entity"].append({"tripUpdate": {"trip": {"tripId": trip}, "delay": delay}})
    return positions, updates


def clean(*trains, now=NOW):
    return cleaning.limpiar_trenes(*renfe(trains, now), cleaning.leer_horarios(GTFS), STATIONS)


def test_timetable_keeps_high_speed_trips_and_their_full_journey():
    timetable = cleaning.leer_horarios(GTFS)
    trips = timetable["viajes"]
    assert sorted(trips) == [f"030631{DAY}", f"030632{DAY}"]  # the MD train is left out
    full = trips[f"030631{DAY}"]
    assert full["producto"] == "AVE" and [c for c, _ in full["paradas"]] == ["60000", "50500", "51003"]  # no Turístico
    assert trips[f"030632{DAY}"]["completo"] == f"030631{DAY}"  # the leg points at the full journey
    assert timetable["estaciones"]["50500"]["lat"] == 37.8888


def test_live_train_is_cleaned_against_its_full_journey():
    [train] = clean(("03063", 2, 38.5, -4.3, "50500", "IN_TRANSIT_TO", 720))  # Renfe points at the leg
    assert (train["product"], train["origin"], train["destination"]) == \
        ("AVE", "Madrid-Puerta de Atocha", "Sevilla-Santa Justa")
    assert (train["next_station"], train["next_lat"]) == ("Córdoba", 37.8888)
    assert train["delay_min"] == 12 and train["next_arrival"] == f"{DAY}T18:52:00"  # 18:40 + 12 min
    assert train["observed_at"] == "2026-12-13T17:00:00+00:00"  # from the updates header, not the late one
    assert len(train["route"]) == 3


def test_trains_outside_the_rules_are_dropped():
    assert clean(("18014", 1, 42.0, -4.2, None, "IN_TRANSIT_TO", 0),   # not high speed
                 ("03063", 1, 48.8, 2.3, None, "IN_TRANSIT_TO", 0),    # in France
                 ("", 1, 40.0, -4.0, None, "IN_TRANSIT_TO", 0)) == []  # no number


def test_impossible_delay_is_dropped_but_the_train_is_kept():
    [train] = clean(("03063", 1, 38.5, -4.3, "50500", "IN_TRANSIT_TO", -207 * 60))
    assert train["delay_min"] is None and train["next_arrival"] == f"{DAY}T18:40:00"


def test_a_train_repeated_per_leg_is_kept_once_with_its_stop():
    trains = clean(("03063", 1, 38.5, -4.3, None, "IN_TRANSIT_TO", 0),
                   ("03063", 2, 38.5, -4.3, "50500", "IN_TRANSIT_TO", 0))
    assert [(t["id"], t["next_station"]) for t in trains] == [("03063", "Córdoba")]


def test_stopped_train_keeps_renfes_next_station():
    # Renfe gives the station the train leaves for, even while it is still standing at Córdoba
    [train] = clean(("03063", 1, 37.889, -4.79, "51003", "STOPPED_AT", 0))
    assert train["next_station"] == "Sevilla-Santa Justa"


def test_stopped_train_without_a_stop_is_at_the_nearest_one():
    [train] = clean(("03063", 1, 37.889, -4.79, None, "STOPPED_AT", 0))
    assert train["next_station"] == "Córdoba"


def test_moving_train_without_a_stop_heads_for_the_first_one_not_reached():
    [train] = clean(("03063", 1, 38.0, -4.6, None, "IN_TRANSIT_TO", 0), now=NOW + 50 * 60)  # 18:50, Córdoba passed
    assert train["next_station"] == "Sevilla-Santa Justa"


def test_expected_time_handles_midnight_and_trips_from_yesterday():
    late = datetime(2026, 12, 13, 23, 50, tzinfo=config.LOCAL_TZ)
    assert f"{cleaning.hora_prevista('24:10:00', 0, late):%d %H:%M}" == "14 00:10"
    early = datetime(2026, 12, 14, 0, 20, tzinfo=config.LOCAL_TZ)
    assert f"{cleaning.hora_prevista('23:55:00', 600, early):%d %H:%M}" == "14 00:05"


class FakeRenfe:
    """Stands in for httpx.Client: Renfe's live files and timetable from the saved sample, or a failure."""

    def __init__(self, timetable_ok=True):
        self.timetable_ok, self.calls = timetable_ok, []

    def get(self, url, **kw):
        self.calls.append(url)
        request = httpx.Request("GET", url)
        if url == config.RENFE_GTFS_URL:
            if not self.timetable_ok:
                return httpx.Response(503, request=request)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as z:
                for f in (SAMPLES / "horarios").glob("*.txt"):
                    z.writestr(f.name, f.read_bytes())
            return httpx.Response(200, content=buffer.getvalue(), request=request)
        name = {"vehicle_positions_LD.json": "posiciones.json", "trip_updates_LD.json": "actualizaciones.json"}
        return httpx.Response(200, content=(SAMPLES / name[url.rsplit("/", 1)[1]]).read_bytes(), request=request)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setitem(sources._TIMETABLE, "key", None)
    monkeypatch.setattr(sources, "_stations", lambda: STATIONS)
    return tmp_path


def test_live_trains_from_renfe_are_cleaned_and_drawn_on_the_tracks(data_dir):
    client = FakeRenfe()
    trains = sources.fetch_live_trains(client)
    assert trains and (data_dir / "renfe_gtfs.zip").exists()
    assert max(len(t["route"]) for t in trains) > 20  # stops joined along the tracks, not straight lines
    sources.fetch_live_trains(client)
    assert client.calls.count(config.RENFE_GTFS_URL) == 1  # the timetable is downloaded once a day


def test_timetable_download_failure_uses_the_saved_one(data_dir):
    sources.fetch_live_trains(FakeRenfe())
    saved = data_dir / "renfe_gtfs.zip"
    os.utime(saved, (0, 0))  # saved on another day: a new download is due, and fails
    assert sources.fetch_live_trains(FakeRenfe(timetable_ok=False))


def test_no_timetable_at_all_stops_the_live_trains(data_dir):
    with pytest.raises(httpx.HTTPStatusError):
        sources.fetch_live_trains(FakeRenfe(timetable_ok=False))


def incident(**kw):
    return {"title": "", "detail": "", "line": "", "lat": None, "lon": None, **kw}


def test_incident_naming_high_speed_is_kept():
    assert cleaning.es_relevante_alta_velocidad(incident(title="Retrasos en trenes AVE Madrid-Sevilla"), STATIONS)


def test_commuter_or_unlocated_incident_is_dropped():
    assert not cleaning.es_relevante_alta_velocidad(
        incident(title="C-4: frecuencia reducida", line="C4", lat=40.4, lon=-3.7), STATIONS)
    assert not cleaning.es_relevante_alta_velocidad(incident(title="Ascensor fuera de servicio"), STATIONS)


def test_incidents_are_filtered_located_and_trimmed():
    notices = {"incidents": [
        {"id": 1, "title": "Obras", "text": "Afecciones entre Madrid-Puerta de Atocha y Toledo", "start": 1797180731,
         "svc": {"severity": 2, "lines": []}},
        {"id": 2, "title": "Ascensor", "text": "Fuera de servicio", "effect": "access"},
        {"id": 3, "title": "Metro", "text": "Línea 1", "noSvc": True},
        {"id": 4, "title": "AVE", "text": "x" * 5000, "svc": {"severity": 3}},
    ]}
    found = cleaning.limpiar_incidencias(notices, STATIONS)
    assert [i["id"] for i in found] == ["trenalia-1", "trenalia-4"]
    assert (found[0]["lat"], found[0]["lon"]) == (40.4066, -3.6914)  # located by the station named in the text
    assert len(found[1]["detail"]) == 2000


def test_saved_sample_cleans_to_high_speed_trains_only():
    files = {p.name: p.read_text(encoding="utf-8-sig") for p in (SAMPLES / "horarios").glob("*.txt")}
    positions, updates = (json.loads((SAMPLES / f).read_text(encoding="utf-8"))
                          for f in ("posiciones.json", "actualizaciones.json"))
    trains = cleaning.limpiar_trenes(positions, updates, cleaning.leer_horarios(files), STATIONS)
    assert trains and all(t["product"] in ("AVE", "Avant", "AVE TGV", "AVLO") for t in trains)
    assert all(cleaning.posicion_valida(t["lat"], t["lon"]) for t in trains)
    assert len({t["id"] for t in trains}) == len(trains)


def test_demo_cells_are_not_run_by_the_program():
    names = cleaning.load()
    assert "limpiar_trenes" in names and "posiciones" not in names and "tabla" not in names


def test_offline_simulation_produces_valid_trains():
    trains, incidents = sources.simulate(at=0)
    assert trains and all(cleaning.posicion_valida(t["lat"], t["lon"]) for t in trains)


def test_count_uses_the_right_noun_form():
    from services.common.text import count
    assert count(1, "incidencia") == "1 incidencia" and count(3, "incidencia") == "3 incidencias"
    assert count(1, "tren", "trenes") == "1 tren" and count(0, "tren", "trenes") == "0 trenes"
