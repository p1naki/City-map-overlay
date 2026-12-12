import math

import pytest

from city_map_overlay import create_overlay as overlay


def test_mercator_reference_coordinates():
    # EPSG:3857 reference coordinates, in metres, for 45° N, 10° E.
    assert overlay.mercator(45, 10) == pytest.approx((1113194.908, 5621521.486), abs=0.001)


@pytest.mark.parametrize('lat, lon', [(51.5074, -0.1278), (22.5646, 88.352)])
def test_centres_and_ground_scale(lat, lon):
    city = {'lat': lat, 'lon': lon}
    cx, cy = overlay.project(city, lat, lon)
    assert (cx, cy) == pytest.approx((overlay.MAP_WIDTH / 2, overlay.MAP_HEIGHT / 2))

    # Move 100 ground metres east and north on the projection's reference sphere.
    angular_step = math.degrees(100 / 6378137)
    east = overlay.project(city, lat, lon + angular_step / math.cos(math.radians(lat)))
    north = overlay.project(city, lat + angular_step, lon)
    assert (east[0] - cx) * overlay.SCALE == pytest.approx(100, abs=0.002)
    assert (cy - north[1]) * overlay.SCALE == pytest.approx(100, abs=0.002)


def test_antimeridian_continuity():
    city = {'lat': 0, 'lon': 179.99}
    x, y = overlay.project(city, 0, -179.99)
    assert (x - overlay.MAP_WIDTH / 2) * overlay.SCALE == pytest.approx(2226.39, abs=0.01)
    assert y == overlay.MAP_HEIGHT / 2
