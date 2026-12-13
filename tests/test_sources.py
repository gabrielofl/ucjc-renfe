"""Data cleaning applied to the live feeds before anything is stored."""
import pytest

from services.collector import sources


@pytest.mark.parametrize("delay, expected", [(None, None), (5, 5), (0, 0), (-15, -15), (-16, None), (-207, None)])
def test_impossible_early_running_is_dropped(delay, expected):
    assert sources._plausible_delay(delay) == expected


@pytest.mark.parametrize("lat, lon, ok", [
    (40.4, -3.7, True),     # Madrid
    (43.36, -8.4, True),    # A Coruña
    (42.7, 2.9, False),     # Perpignan (France)
    (48.8, 2.3, False),     # Paris
    (None, -3.7, False),
])
def test_only_mainland_spain_positions_are_kept(lat, lon, ok):
    assert sources.valid_position(lat, lon) is ok


def incident(**kw):
    return {"title": "", "detail": "", "line": "", "lat": None, "lon": None, **kw}


def test_incident_naming_high_speed_is_kept():
    assert sources._hs_relevant(incident(title="Retrasos en trenes AVE Madrid-Sevilla"))


def test_commuter_or_unlocated_incident_is_dropped():
    assert not sources._hs_relevant(incident(title="C-4: frecuencia reducida", line="C4", lat=40.4, lon=-3.7))
    assert not sources._hs_relevant(incident(title="Ascensor fuera de servicio"))


def test_offline_simulation_produces_valid_trains():
    trains, incidents = sources.simulate(at=0)
    assert trains and all(sources.valid_position(t["lat"], t["lon"]) for t in trains)


def test_count_uses_the_right_noun_form():
    from services.common.text import count
    assert count(1, "incidencia") == "1 incidencia" and count(3, "incidencia") == "3 incidencias"
    assert count(1, "tren", "trenes") == "1 tren" and count(0, "tren", "trenes") == "0 trenes"
