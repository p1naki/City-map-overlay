"""Project city coordinates onto the shared SVG map area."""

import math

RADIUS = 6378137
SCALE = 47.57544244643805  # Ground metres per SVG unit at each centre.
MAP_WIDTH, MAP_HEIGHT = 1320, 960


def mercator(lat, lon):
    return RADIUS * math.radians(lon), RADIUS * math.asinh(math.tan(math.radians(lat)))


def project(city, lat, lon):
    x, y = mercator(lat, math.remainder(lon - city['lon'], 360))
    _, cy = mercator(city['lat'], 0)
    factor = math.cos(math.radians(city['lat'])) / SCALE
    return MAP_WIDTH / 2 + x * factor, MAP_HEIGHT / 2 - (y - cy) * factor


def bounds(city):
    cx, cy = mercator(city['lat'], city['lon'])
    factor = SCALE / math.cos(math.radians(city['lat']))
    # A small margin retains crossing geometries at the clipping boundary.
    dx, dy = (MAP_WIDTH / 2 + 20) * factor, (MAP_HEIGHT / 2 + 20) * factor
    south = math.degrees(math.atan(math.sinh((cy - dy) / RADIUS)))
    north = math.degrees(math.atan(math.sinh((cy + dy) / RADIUS)))
    west, east = (math.remainder(math.degrees(x / RADIUS), 360) for x in (cx - dx, cx + dx))
    return ','.join(f'{v:.7f}' for v in (south, west, north, east))
