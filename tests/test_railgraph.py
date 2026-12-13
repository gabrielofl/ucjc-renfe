"""Routing over the bundled high-speed track graph (draws Renfe trains stop to stop, places Ouigo/Iryo on the line)."""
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


def test_station_tracks_and_tunnel_gaps_are_joined_to_the_line():
    # Segovia-Guiomar and Cuenca sit on station tracks that the IGN data leaves apart from the line
    for a, b in [((40.4720, -3.6825), (40.9105, -4.0966)), ((40.4065, -3.6895), (40.0352, -2.1444))]:
        route = railgraph.route_through([a, b])
        assert route is not None and geo.km(a, b) < route[1][-1] < geo.km(a, b) * 1.6
