"""Deterministic risk analysis shared by the agent tool and the notebook."""
from datetime import datetime, timedelta, timezone

from services.analysis import risk

T0 = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def sample(tid, seconds, lat, lon):
    return {"train_id": tid, "observed_at": (T0 + timedelta(seconds=seconds)).isoformat(), "lat": lat, "lon": lon}


def test_speed_and_heading_from_two_gps_fixes():
    # ~0.1° of latitude northwards in 2 minutes ≈ 11 km → ≈ 333 km/h, heading north.
    speeds = risk.derive_speeds([sample("1", 0, 40.0, -3.7), sample("1", 120, 40.1, -3.7)])
    assert 320 < speeds["1"]["speed_kmh"] < 345 and speeds["1"]["heading_deg"] == 0


def test_gps_jump_faster_than_any_train_is_rejected():
    assert risk.derive_speeds([sample("1", 0, 40.0, -3.7), sample("1", 60, 41.0, -3.7)])["1"] is None


def test_single_fix_has_no_speed():
    assert risk.derive_speeds([sample("1", 0, 40.0, -3.7)])["1"] is None


def test_closing_speed_sign():
    a = {"lat": 40.0, "lon": -3.7, "speed_kmh": 200, "heading_deg": 0}
    b_ahead_towards = {"lat": 40.1, "lon": -3.7, "speed_kmh": 200, "heading_deg": 180}
    b_ahead_away = {**b_ahead_towards, "heading_deg": 0, "speed_kmh": 250}
    assert risk.closing_speed(a, b_ahead_towards) > 0
    assert risk.closing_speed(a, b_ahead_away) < 0
    assert risk.closing_speed(a, {**b_ahead_towards, "speed_kmh": None}) is None


def test_estimated_trains_are_excluded_and_pairs_listed():
    trains = [{"id": "1", "lat": 40.0, "lon": -3.7, "delay_min": 20},
              {"id": "2", "lat": 40.02, "lon": -3.7, "delay_min": 0},
              {"id": "est", "lat": 40.01, "lon": -3.7, "delay_min": None, "estimated": True}]
    report = risk.analyze(trains, [], {})
    assert report["trenes_observados"] == 2
    assert [p["trenes"] for p in report["parejas_cercanas"]] == [["1", "2"]]
    assert report["parejas_cercanas"][0]["misma_via_confirmada"] is False
    assert report["limitaciones"]


def test_focus_filters_by_train():
    trains = [{"id": "1", "lat": 40.0, "lon": -3.7, "delay_min": 20}, {"id": "2", "lat": 40.02, "lon": -3.7, "delay_min": 30}]
    out = risk.select_focus(risk.analyze(trains, [], {}), "retrasos", ["2"])
    assert out["foco"] == "retrasos" and [r["tren"] for r in out["retrasos_15_min"]] == ["2"]
    assert risk.select_focus(risk.analyze(trains, [], {}), "inventado")["foco"] == "todo"
