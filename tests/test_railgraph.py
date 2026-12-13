"""Routing over the bundled high-speed track graph (used to place Ouigo/Iryo trains on the line)."""
from services.collector import railgraph
from services.common import geo

MADRID, CORDOBA, SEVILLA = (40.4065, -3.6895), (37.8885, -4.7895), (37.3919, -5.9756)


def test_route_follows_the_tracks_and_is_longer_than_the_straight_line():
    route = railgraph.route_through([MADRID, CORDOBA, SEVILLA])
    assert route is not None
    points, stop_km = route
    assert stop_km[0] == 0 and stop_km[1] < stop_km[2]
    straight = geo.km(MADRID, SEVILLA)
    assert straight < stop_km[-1] < straight * 1.4  # real line Madrid–Sevilla ≈ 470 km
    assert geo.km(points[0], MADRID) < 2 and geo.km(points[-1], SEVILLA) < 2


def test_stop_off_the_network_gives_no_route():
    assert railgraph.route_through([MADRID, (39.57, 2.65)]) is None  # Palma de Mallorca
