"""Compare two cities in an editable SVG at the same ground scale."""

import argparse
import re
import sys
from pathlib import Path

from platformdirs import user_cache_path

from .city_tiles import fetch_tiles
from .colours import DEFAULT_A, DEFAULT_B, parse_colour
from .map_data import (
    EXAMPLES,
    USER_AGENT,
    atomic_write,
    fetch,
    request_bytes,
    request_json,
    resolve_city,
    validate_centre,
)
from .projection import MAP_HEIGHT, MAP_WIDTH, RADIUS, SCALE, bounds, mercator, project
from .svg import (
    HEIGHT,
    LEFT,
    TOP,
    WIDTH,
    city_layer,
    feature_path,
    inside,
    path_data,
    place_labels,
    points,
    render_svg,
    rings,
    segments,
    text,
    visible,
)

CACHE = user_cache_path('city-map-overlay', appauthor=False)

# Keep the original module's functions and constants importable from the 0.1.0 path.
__all__ = [
    'CACHE', 'EXAMPLES', 'HEIGHT', 'LEFT', 'MAP_HEIGHT', 'MAP_WIDTH', 'RADIUS', 'SCALE',
    'TOP', 'USER_AGENT', 'WIDTH', 'atomic_write', 'bounds', 'build', 'city_layer',
    'feature_path', 'fetch', 'fetch_tiles', 'filename_part', 'inside', 'main', 'mercator', 'path_data',
    'place_labels', 'points', 'project', 'request_bytes', 'request_json', 'resolve_city',
    'rings', 'segments', 'text', 'visible',
]


def build(cities, datasets, output):
    atomic_write(output, render_svg(cities, datasets).encode('utf-8'))
    print(f'Created {output}', flush=True)


def filename_part(value):
    return re.sub(r'[^\w]+', '-', value.casefold()).strip('-')[:55] or 'city'


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cities', nargs='*', metavar='CITY', help='two city names (default: London Kolkata)')
    parser.add_argument('--centre-a', nargs=2, type=float, metavar=('LAT', 'LON'), help='set the first city centre')
    parser.add_argument('--centre-b', nargs=2, type=float, metavar=('LAT', 'LON'), help='set the second city centre')
    parser.add_argument('--colour-a', '--color-a', type=parse_colour, default=DEFAULT_A, metavar='COLOUR',
                        help='first city colour, as a CSS name or hex code (default: %(default)s)')
    parser.add_argument('--colour-b', '--color-b', type=parse_colour, default=DEFAULT_B, metavar='COLOUR',
                        help='second city colour, as a CSS name or hex code (default: %(default)s)')
    parser.add_argument('-o', '--output', type=Path, help='output SVG path (default: named for the pair)')
    parser.add_argument('--cache-dir', type=Path, default=CACHE, help='directory for downloaded data (default: %(default)s)')
    args = parser.parse_args(argv)
    queries = [q.strip() for q in args.cities] if args.cities else ['London', 'Kolkata']
    if len(queries) != 2 or not all(queries):
        parser.error('Supply two city names, or omit both for London and Kolkata.')
    if args.output and args.output.suffix.lower() != '.svg':
        parser.error('The output filename must end in .svg.')

    cities, filenames = [], []
    try:
        slots = [('city-a', args.centre_a, args.colour_a), ('city-b', args.centre_b, args.colour_b)]
        for _, coords, _ in slots:
            if coords is not None:
                validate_centre(*coords)
        for query, (layer_id, coords, color) in zip(queries, slots):
            name, lat, lon, centre = resolve_city(query, coords, args.cache_dir)
            key = query.casefold()
            if key in EXAMPLES and coords is None and all(c['id'] != key for c in cities):
                layer_id = key
            cities.append({'id': layer_id, 'name': name, 'lat': lat, 'lon': lon, 'centre': centre, 'color': color})
            part = filename_part(query)
            filenames.append(f'{part}-{lat}_{lon}' if coords else part)
            print(f'{name} ({centre}) at {lat:.5f}, {lon:.5f}', flush=True)
        output = args.output or Path(f'{filenames[0]}_{filenames[1]}_overlay.svg')
        build(cities, [fetch(city, args.cache_dir) for city in cities], output)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f'{parser.prog}: {error}\n')


if __name__ == '__main__':
    main()
