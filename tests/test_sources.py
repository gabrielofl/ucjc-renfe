"""Data cleaning applied to the live feeds before anything is stored (notebooks/limpieza_datos.ipynb)."""
import json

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


def test_only_high_speed_trains_with_valid_positions_are_kept():
    fleet = {"fechaActualizacion": 1797180731, "trenes": [
        {"codComercial": "03063", "codProduct": 2, "latitud": 40.0, "longitud": -4.0, "ultRetraso": "12",
         "codOrigen": "60000", "codDestino": "51003", "codEstSig": "51003"},
        {"codComercial": "18014", "codProduct": 16, "latitud": 42.0, "longitud": -4.2},    # media distancia
        {"codComercial": "09730", "codProduct": 2, "latitud": 48.8, "longitud": 2.3},      # in France
        {"codComercial": "02140", "codProduct": 28, "latitud": 39.0, "longitud": -3.0, "ultRetraso": "-207"},
        {"codComercial": "", "codProduct": 2, "latitud": 40.0, "longitud": -4.0},           # no number
    ]}
    trains = cleaning.limpiar_trenes(fleet, None, STATIONS, {2, 3, 25, 28})
    assert [t["id"] for t in trains] == ["03063", "02140"]
    ave, avlo = trains
    assert (ave["product"], ave["origin"], ave["destination"], ave["delay_min"]) == \
        ("AVE", "Madrid-Puerta de Atocha", "Sevilla-Santa Justa", 12)
    assert (ave["next_lat"], ave["next_lon"]) == (37.3916, -5.9756)
    assert avlo["product"] == "AVLO" and avlo["delay_min"] is None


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
    fleet = json.loads((SAMPLES / "flota.json").read_text(encoding="utf-8"))
    routes = json.loads((SAMPLES / "rutas.json").read_text(encoding="utf-8"))
    trains = cleaning.limpiar_trenes(fleet, routes, STATIONS, {2, 3, 25, 28})
    assert trains and all(t["product"] in ("AVE", "Avant", "AVE TGV", "AVLO") for t in trains)
    assert all(cleaning.posicion_valida(t["lat"], t["lon"]) for t in trains)


def test_demo_cells_are_not_run_by_the_program():
    names = cleaning.load()
    assert "limpiar_trenes" in names and "flota" not in names and "tabla" not in names


def test_offline_simulation_produces_valid_trains():
    trains, incidents = sources.simulate(at=0)
    assert trains and all(cleaning.posicion_valida(t["lat"], t["lon"]) for t in trains)


def test_count_uses_the_right_noun_form():
    from services.common.text import count
    assert count(1, "incidencia") == "1 incidencia" and count(3, "incidencia") == "3 incidencias"
    assert count(1, "tren", "trenes") == "1 tren" and count(0, "tren", "trenes") == "0 trenes"
