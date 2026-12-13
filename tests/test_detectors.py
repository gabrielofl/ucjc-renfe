"""Alert detectors (criteria CR-*): each rule fires on the situation it describes and stays quiet otherwise."""
from services.collector import detectors as d


def train(tid, delay=0, lat=40.0, lon=-3.7, **kw):
    return {"id": tid, "delay_min": delay, "lat": lat, "lon": lon, "origin": "A", "destination": "B", **kw}


def test_delay_threshold_levels():
    alerts = d.delay_threshold([train("1", 14), train("2", 15), train("3", 30), train("4", None)])
    assert [(a["train_ids"], a["level"], a["criterion"]) for a in alerts] == [
        (["2"], "warning", "CR-RET-01"), (["3"], "critical", "CR-RET-01")]


def test_delay_growth_needs_steady_growth():
    growing = {"1": [{"delay_min": m} for m in (2, 4, 7)]}
    zigzag = {"1": [{"delay_min": m} for m in (2, 9, 4, 8)]}
    assert d.delay_growth([train("1")], growing)[0]["criterion"] == "CR-RET-02"
    assert d.delay_growth([train("1")], zigzag) == []
    assert d.delay_growth([train("1")], {"1": [{"delay_min": 1}, {"delay_min": 9}]}) == []  # < 3 samples


def test_running_early_then_on_time_is_not_a_growing_delay():
    assert d.delay_growth([train("1")], {"1": [{"delay_min": m} for m in (-8, -4, 0)]}) == []


def test_delay_outlier_against_the_fleet():
    fleet = [train(str(i), 2) for i in range(9)] + [train("x", 40)]
    alerts = d.delay_outliers(fleet)
    assert [a["train_ids"] for a in alerts] == [["x"]] and alerts[0]["level"] == "info"
    assert d.delay_outliers(fleet[:5]) == []  # too few trains for statistics


def test_incident_affecting_several_trains_is_grouped_by_place():
    incs = [{"id": "i1", "lat": 40.0, "lon": -3.7, "severity": 3, "title": "Obras", "detail": "corto"},
            {"id": "i2", "lat": 40.0, "lon": -3.7, "severity": 3, "title": "Obras", "detail": "aviso largo"},
            {"id": "i3", "lat": 40.0, "lon": -3.7, "severity": 0, "title": "Ascensor", "detail": ""}]
    trains = [train("1"), train("2", lat=40.01), train("far", lat=42.0)]
    alerts = d.incident_impact(trains, incs)
    assert len(alerts) == 1
    a = alerts[0]
    assert a["criterion"] == "CR-INC-01" and a["train_ids"] == ["1", "2"] and a["incident_id"] == "i2"
    assert a["title"] == "Obras (y 1 aviso más): 2 trenes en el entorno"


def test_proximity_ignores_trains_at_a_station():
    a, b = train("1", lat=40.0), train("2", lat=40.005)
    assert d.proximity([a, b])[0]["criterion"] == "CR-PRX-01"
    assert d.proximity([a, b], station_km=lambda lat, lon: 0.3) == []


def test_stale_data():
    assert d.stale_data("live", {"x": "timeout"}, [])[0]["level"] == "warning"
    assert d.stale_data("live", {"x": "timeout"}, [train("1")])[0]["level"] == "info"
    assert d.stale_data("live", {}, [train("1")]) == []


def test_alert_ids_are_stable_so_alerts_are_not_duplicated():
    trains = [train("1", 20)]
    assert d.detect_all(trains, [], {}) == d.detect_all(trains, [], {})
    assert [a["id"] for a in d.detect_all(trains, [], {})] == ["delay:1"]
