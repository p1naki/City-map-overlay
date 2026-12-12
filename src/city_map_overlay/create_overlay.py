"""Compare two cities in an editable SVG at the same ground scale."""

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import ssl
import sys
import tempfile
import time
from datetime import UTC, datetime
from html import escape
from http.client import HTTPException, IncompleteRead
from itertools import pairwise
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from platformdirs import user_cache_path

from .city_tiles import fetch_tiles

CACHE = user_cache_path('city-map-overlay', appauthor=False)
RADIUS = 6378137
SCALE = 47.57544244643805  # Ground metres per SVG unit at each centre.
WIDTH, HEIGHT = 1440, 1240
LEFT, TOP, MAP_WIDTH, MAP_HEIGHT = 60, 180, 1320, 960
EXAMPLES = {
    'london': ('London', 51.5074, -0.1278, 'Charing Cross'),
    'kolkata': ('Kolkata', 22.5646, 88.352, 'Esplanade / Dharmatala'),
}
USER_AGENT = 'city-map-overlay (+https://github.com/p1naki/City-map-overlay)'


def atomic_write(path, content):
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temporary_path = Path(tmp.name)
            tmp.write(content)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def request_bytes(request, service, timeout):
    request.add_header('User-Agent', USER_AGENT)
    request.add_header('Accept-Encoding', 'gzip')
    for attempt in range(3):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = response.read()
                if response.headers.get('Content-Encoding') == 'gzip':
                    payload = gzip.decompress(payload)
            return payload
        except HTTPError as error:
            if error.code not in (502, 503, 504) or attempt == 2:
                raise RuntimeError(f'{service} request failed: {error}') from error
        except (OSError, HTTPException, EOFError) as error:
            cause = getattr(error, 'reason', error)
            if attempt == 2 or not isinstance(cause, (ConnectionError, TimeoutError, ssl.SSLEOFError, IncompleteRead, EOFError)):
                raise RuntimeError(f'{service} request failed: {error}') from error
        print(f'{service} temporarily unavailable. Retrying...', flush=True)
        time.sleep(2 ** (attempt + 1))


def request_json(request, service, timeout):
    payload = request_bytes(request, service, timeout)
    try:
        return json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError(f'{service} did not return JSON. The service may be unavailable.') from error


def resolve_city(query, coordinates, cache):
    if coordinates is not None:
        lat, lon = coordinates
        if not (-85.051129 <= lat <= 85.051129 and -180 <= lon <= 180):
            raise ValueError('A centre needs latitude between -85.051129 and 85.051129 and longitude between -180 and 180.')
        return query, lat, lon, f'{lat:.5f}, {lon:.5f}'
    if query.casefold() in EXAMPLES:
        return EXAMPLES[query.casefold()]

    key = hashlib.sha256(query.casefold().encode()).hexdigest()[:20]
    target = cache / f'place-{key}.json'
    if target.is_file():
        return json.loads(target.read_bytes())
    params = urlencode({'q': query, 'layer': 'city', 'lang': 'en', 'limit': 1})
    result = request_json(Request(f'https://photon.komoot.io/api/?{params}'), 'City lookup (Photon)', 30)
    if not result.get('features'):
        raise ValueError(f'No city found for "{query}". Include its region or country, or supply its centre coordinates.')
    feature = result['features'][0]
    lon, lat = feature['geometry']['coordinates']
    place = feature['properties']
    location = ', '.join(filter(None, (place.get('state'), place.get('country'))))
    city = (place['name'], lat, lon, location or f'{lat:.5f}, {lon:.5f}')
    cache.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(city).encode())
    return city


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


def fetch(city, cache):
    endpoint = os.environ.get('OVERPASS_URL')
    if not endpoint:
        for key, (_, lat, lon, _) in EXAMPLES.items():
            saved = cache / f'{key}.json'
            if (city['lat'], city['lon']) == (lat, lon) and saved.is_file():
                return json.loads(saved.read_bytes())
    bbox = bounds(city)
    query = f'''[out:json][timeout:90][bbox:{bbox}];
    (
      way[highway~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"];
      way[waterway~"^(river|canal)$"];
      way[natural=water][water~"^(river|canal)$"];
      relation[natural=water][water~"^(river|canal)$"];
      way[waterway=riverbank];
      relation[waterway=riverbank];
      way[railway=rail][service!~"^(yard|siding|spur)$"];
      node[place~"^(city|town|suburb)$"];
    );
    out body geom({bbox});'''
    source_key = f'{endpoint} {query}' if endpoint else f'openfreemap-v1 {bbox} {SCALE}'
    key = hashlib.sha256(source_key.encode()).hexdigest()[:20]
    target = cache / f'features-{key}.json'
    if target.is_file():
        return json.loads(target.read_bytes())
    print(f"Fetching {city['name']} vector features...", flush=True)
    if endpoint:
        request = Request(endpoint, data=urlencode({'data': query}).encode())
        data = request_json(request, f"Map data for {city['name']} (Overpass)", 150)
    else:
        data = fetch_tiles(city, bbox, SCALE, request_bytes, request_json)
    if data.get('remark') or data.get('error'):
        raise RuntimeError(f"Overpass: {data.get('remark') or data['error']}")
    if not data.get('elements'):
        raise RuntimeError(f"No features returned for {city['name']}")
    cache.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(data, separators=(',', ':')).encode())
    print(f"Cached {city['name']}: {len(data['elements']):,} features", flush=True)
    return data


def points(city, geometry):
    return [project(city, p['lat'], p['lon']) for p in geometry if p and 'lat' in p]


def segments(geometry):
    result, current = [], []
    for p in geometry:
        if p and 'lat' in p:
            current.append(p)
        else:
            if len(current) > 1:
                result.append(current)
            current = []
    if len(current) > 1:
        result.append(current)
    return result


def path_data(coords, close=False):
    if len(coords) < 2:
        return ''
    return 'M' + 'L'.join(f'{x:.2f},{y:.2f}' for x, y in coords) + ('Z' if close else '')


def visible(coords):
    return coords and min(x for x, _ in coords) <= MAP_WIDTH and max(x for x, _ in coords) >= 0 and min(y for _, y in coords) <= MAP_HEIGHT and max(y for _, y in coords) >= 0


def rings(members):
    """Join multipolygon member ways; never close an incomplete ring artificially."""
    result = []
    unused = [[(p['lat'], p['lon']) for p in segment]
              for m in members if m.get('type') == 'way'
              for segment in segments(m.get('geometry', []))]
    unused = [line for line in unused if len(line) >= 2]
    while unused:
        line = unused.pop()
        while line[0] != line[-1]:
            for i, other in enumerate(unused):
                if line[-1] == other[0]:
                    line.extend(other[1:])
                elif line[-1] == other[-1]:
                    line.extend(other[-2::-1])
                elif line[0] == other[-1]:
                    line = other[:-1] + line
                elif line[0] == other[0]:
                    line = other[:0:-1] + line
                else:
                    continue
                unused.pop(i)
                break
            else:
                break
        if line[0] == line[-1]:
            result.append(line)
    return result


def feature_path(city, element, close=False):
    title = escape(element.get('tags', {}).get('name:en') or element.get('tags', {}).get('name', ''))
    parts = []
    for segment in segments(element.get('geometry', [])):
        coords = points(city, segment)
        if visible(coords):
            parts.append(path_data(coords, close and segment[0] == segment[-1]))
    return f'<path d="{" ".join(parts)}"><title>{title}</title></path>' if parts else ''


def inside(point, ring):
    x, y = point
    result = False
    for (ax, ay), (bx, by) in pairwise(ring):
        if (ay > y) != (by > y) and x < (bx-ax)*(y-ay)/(by-ay)+ax:
            result = not result
    return result


def city_layer(city, data, labels):
    groups = {name: [] for name in ['water', 'banks', 'rivers', 'rail', 'tertiary', 'secondary', 'primary', 'trunk', 'motorway']}
    water_members = {m['ref'] for e in data['elements'] if e['type'] == 'relation'
                     for m in e.get('members', []) if m.get('type') == 'way'}
    for e in data['elements']:
        tags = e.get('tags', {})
        if e['type'] == 'polygon':
            d = ' '.join(path_data(points(city, ring), True) for ring in e['rings'])
            groups['water'].append(f'<path d="{d}" fill-rule="evenodd"/>')
        elif e['type'] == 'relation':
            members = e.get('members', [])
            outer = rings([m for m in members if m.get('role', '') in ('outer', '')])
            inner = rings([m for m in members if m.get('role') == 'inner'])
            complete = outer + [ring for ring in inner if any(inside(ring[0], boundary) for boundary in outer)]
            coords_list = [[project(city, *p) for p in ring] for ring in complete]
            d = ' '.join(path_data(coords, True) for coords in coords_list if visible(coords))
            if d:
                groups['water'].append(f'<path d="{d}" fill-rule="evenodd"><title>{escape(tags.get("name:en", tags.get("name", "River area")))}</title></path>')
            for member in e.get('members', []):
                if member.get('type') == 'way':
                    groups['banks'].append(feature_path(city, member))
        elif e['type'] == 'way':
            if tags.get('highway'):
                kind = tags['highway'].removesuffix('_link')
                if kind in groups:
                    groups[kind].append(feature_path(city, e))
            elif tags.get('railway') == 'rail':
                groups['rail'].append(feature_path(city, e))
            elif tags.get('waterway') in ('river', 'canal'):
                groups['rivers'].append(feature_path(city, e))
            elif e['id'] not in water_members:
                geometry = e.get('geometry', [])
                if geometry and all(geometry) and geometry[0] == geometry[-1]:
                    groups['water'].append(feature_path(city, e, close=True))
                else:
                    groups['banks'].append(feature_path(city, e))
    styles = {
        'water': f'fill="{city["color"]}" fill-opacity="0.20" stroke="{city["color"]}" stroke-opacity="0.6" stroke-width="0.7"',
        'banks': 'fill="none" stroke-width="0.75" stroke-opacity="0.65"',
        'rivers': 'fill="none" stroke-width="1.4" stroke-opacity="0.72"',
        'rail': 'fill="none" stroke-width="0.65" stroke-opacity="0.36" stroke-dasharray="3 2"',
        'tertiary': 'fill="none" stroke-width="0.60" stroke-opacity="0.40"',
        'secondary': 'fill="none" stroke-width="0.85" stroke-opacity="0.60"',
        'primary': 'fill="none" stroke-width="1.10" stroke-opacity="0.77"',
        'trunk': 'fill="none" stroke-width="1.65" stroke-opacity="0.88"',
        'motorway': 'fill="none" stroke-width="1.90" stroke-opacity="0.88"',
    }
    result = [f'<g id="{city["id"]}" inkscape:groupmode="layer" inkscape:label="{escape(city["name"])}" stroke="{city["color"]}" stroke-linecap="round" stroke-linejoin="round">',
              f'<title>{escape(city["name"])}: {escape(city["centre"])}; {city["lat"]}, {city["lon"]}</title>']
    for name, features in groups.items():
        result.append(f'<g id="{city["id"]}-{name}" {styles[name]}>')
        if name == 'water':
            result.extend(filter(None, features))
        else:
            # Compound paths retain editable geometry while avoiding tens of
            # thousands of DOM nodes in the browser and in vector editors.
            combined = ' '.join(re.search(r'd="([^"]+)"', feature).group(1)
                                for feature in features if feature)
            if combined:
                result.append(f'<path d="{combined}"/>')
        result.append('</g>')
    result.extend([f'<g id="{city["id"]}-labels" stroke="none">', *labels, '</g>', '</g>'])
    counts = {name: sum(bool(path) for path in paths) for name, paths in groups.items()}
    print(f'{city["name"]} paths: {counts}', flush=True)
    return '\n'.join(result)


def text(x, y, content, size=16, fill='#273340', extra='', max_width=None):
    if max_width and len(content) * size * 0.65 > max_width:
        extra += f' textLength="{max_width}" lengthAdjust="spacingAndGlyphs"'
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>{escape(content)}</text>'


def build(cities, datasets, output):
    cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
    first, second = cities
    title = f'{first["name"]} + {second["name"]}'
    description = (f'{first["name"]} in blue ({first["centre"]}) and {second["name"]} in orange '
                   f'({second["centre"]}). North is up. Roads, railways and waterways are editable SVG paths.')
    metadata = {'source': 'OpenStreetMap contributors', 'license': 'https://www.openstreetmap.org/copyright',
                'generated_utc': datetime.now(UTC).isoformat(),
                'data_timestamps': {c['id']: d['osm3s']['timestamp_osm_base'] for c, d in zip(cities, datasets) if 'osm3s' in d},
                'tilesets': {c['id']: d['tileset'] for c, d in zip(cities, datasets) if 'tileset' in d},
                'projection': 'Web Mercator, scaled separately by cos(centre latitude) and aligned at supplied centres',
                'metres_per_svg_unit_at_centre': SCALE, 'cities': cities,
                'features': 'Main roads through tertiary, railways excluding service tracks, rivers and canals; selected place labels.'}
    svg = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title description">',
           f'<title id="title">{escape(title)} — superimposed at the same ground scale</title>',
           f'<desc id="description">{escape(description)}</desc>',
           '<metadata>' + escape(json.dumps(metadata, ensure_ascii=False)) + '</metadata>',
           f'<defs><clipPath id="map-clip"><rect width="{MAP_WIDTH}" height="{MAP_HEIGHT}"/></clipPath></defs>',
           '<g font-family="Segoe UI, Arial, sans-serif">',
           f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#faf9f6"/>',
           text(60, 49, 'TWO CITIES / ONE SCALE', 13, '#63717b', 'letter-spacing="2.6" font-weight="600"'),
           text(60, 93, title, 40, '#152b39', 'font-weight="650"', 750),
           text(60, 126, 'Centres aligned. North up. Equal ground scale at the centre.', 17, '#566672')]
    for x, city in zip((850, 1130), cities):
        svg.extend([f'<path d="M{x} 74h34" stroke="{city["color"]}" stroke-width="5"/>',
                    text(x + 46, 80, city['name'], 22, city['color'], 'font-weight="600"', 205),
                    text(x + 46, 106, city['centre'], 14, '#566672', max_width=205)])
    svg.extend([
           text(60, 160, 'Main roads · Railways · Rivers and canals', 13, '#63717b'),
           text(1380, 160, f'{MAP_WIDTH*SCALE/1000:.1f} km × {MAP_HEIGHT*SCALE/1000:.1f} km at centre scale', 13, '#63717b', 'text-anchor="end"'),
           f'<g transform="translate({LEFT} {TOP})">',
           f'<rect width="{MAP_WIDTH}" height="{MAP_HEIGHT}" fill="#fffefd"/>',
           '<g clip-path="url(#map-clip)">',
           '<g id="distance-guides" fill="none" stroke="#d4dce0" stroke-width="0.85" stroke-dasharray="4 7">'])
    for km in (10, 20, 30):
        svg.append(f'<circle cx="{cx}" cy="{cy}" r="{km*1000/SCALE:.5f}"/>')
    svg.append(f'<path d="M{cx} 0V{MAP_HEIGHT}M0 {cy}H{MAP_WIDTH}" stroke-opacity="0.55"/></g>')
    for city, data, labels in zip(cities, datasets, place_labels(cities, datasets)):
        svg.append(city_layer(city, data, labels))
    svg.append('</g>')
    for km in (10, 20):
        svg.append(text(cx + 8, cy - km*1000/SCALE - 6, f'{km} km', 11, '#74838c', 'paint-order="stroke" stroke="#fffefd" stroke-width="4"'))
    svg.extend([
        f'<circle cx="{cx}" cy="{cy}" r="8" fill="#fffefd" stroke="#273340" stroke-width="1.6"/>',
        f'<path d="M{cx-14} {cy}h28M{cx} {cy-14}v28" stroke="#273340" stroke-width="1.5"/>',
        text(cx + 21, cy - 13, 'Aligned centres', 12, '#273340', 'paint-order="stroke" stroke="#fffefd" stroke-width="4"'),
        '<g transform="translate(1264 36)"><rect x="-23" y="-18" width="46" height="85" rx="8" fill="#fffefd" fill-opacity="0.94"/><path d="M0 8L-8 37L0 30L8 37Z" fill="#273340"/>' + text(0, 0, 'N', 14, '#273340', 'text-anchor="middle" font-weight="600"') + '</g>',
        f'<rect width="{MAP_WIDTH}" height="{MAP_HEIGHT}" fill="none" stroke="#cbd4d9"/>',
        '</g>',
    ])
    scale_x, scale_y = 60, 1181
    unit = 5000 / SCALE
    svg.append(f'<path d="M{scale_x} {scale_y}h{unit*2:.5f}M{scale_x} {scale_y-5}v10M{scale_x+unit:.5f} {scale_y-5}v10M{scale_x+unit*2:.5f} {scale_y-5}v10" stroke="#273340" stroke-width="2"/>')
    for i, label in enumerate(('0', '5', '10 km')):
        svg.append(text(scale_x + unit * i, scale_y + 23, label, 12, '#566672', 'text-anchor="middle"'))
    svg.extend([
        text(310, 1182, f'{SCALE:.3f} metres per SVG unit at the aligned centres.', 13, '#566672'),
        text(310, 1205, 'Scale varies slightly away from centre with the Mercator projection.', 12, '#74838c'),
        '<a href="https://www.openstreetmap.org/copyright">' + text(1380, 1182, '© OpenStreetMap contributors · ODbL', 13, '#566672', 'text-anchor="end"') + '</a>',
        ('<a href="https://openfreemap.org/">' + text(1260, 1205, 'OpenFreeMap', 12, '#566672', 'text-anchor="end"') + '</a>'
         '<a href="https://openmaptiles.org/">' + text(1380, 1205, '© OpenMapTiles', 12, '#566672', 'text-anchor="end"') + '</a>'
         if metadata['tilesets'] else text(1380, 1205, 'Editable vector layers · Selected features', 12, '#74838c', 'text-anchor="end"')),
        '</g></svg>',
    ])
    atomic_write(output, '\n'.join(svg).encode('utf-8'))
    print(f'Created {output}', flush=True)


def place_labels(cities, datasets):
    # Use only source-data coordinates and names; choose a sparse set for legibility.
    wanted = {
        'london': ['Westminster', 'Greenwich', 'Richmond', 'Wembley', 'Croydon', 'Harrow', 'Bromley', 'Romford', 'Ilford', 'Kingston upon Thames', 'Barnet', 'Enfield'],
        'kolkata': ['Howrah', 'Dum Dum', 'Barasat', 'Barrackpore', 'Bally', 'Serampore', 'Rajpur Sonarpur', 'Baruipur', 'Maheshtala', 'New Town', 'Bidhannagar', 'Budge Budge'],
    }
    boxes, found = [], set()
    cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
    for city, data in zip(cities, datasets):
        labels = []
        preferred = {s.casefold() for s in wanted.get(city['id'], [])}
        used_cells = set()
        candidates = []
        for e in data['elements']:
            if e['type'] != 'node':
                continue
            tags = e.get('tags', {})
            name = tags.get('name:en', tags.get('name', ''))
            if name and (not preferred or name.casefold() in preferred):
                candidates.append((name, e))
        if not preferred:
            priority = {'city': 0, 'town': 1, 'suburb': 2}
            candidates.sort(key=lambda item: (priority.get(item[1]['tags'].get('place'), 3), item[1]['id']))
        for name, e in candidates:
            if (city['id'], name) in found:
                continue
            x, y = project(city, e['lat'], e['lon'])
            cell = (int(4 * x / MAP_WIDTH), int(3 * y / MAP_HEIGHT))
            if not preferred and cell in used_cells:
                continue
            w = len(name) * 7 + 8
            box = (x - 5, y - 15, x + w, y + 5)
            if x < 18 or y < 20 or x + w > MAP_WIDTH - 18 or y > MAP_HEIGHT - 20:
                continue
            if cx - 16 < x < cx + 145 and abs(y-cy) < 32:
                continue
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in boxes):
                continue
            boxes.append(box)
            used_cells.add(cell)
            found.add((city['id'], name))
            labels.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.3" fill="{city["color"]}" stroke="#fffefd"/>')
            labels.append(text(f'{x+6:.2f}', f'{y-4:.2f}', name, 12, city['color'], 'font-weight="600" paint-order="stroke" stroke="#fffefd" stroke-width="3" stroke-linejoin="round"'))
        yield labels


def filename_part(value):
    return re.sub(r'[^\w]+', '-', value.casefold()).strip('-')[:55] or 'city'


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cities', nargs='*', metavar='CITY', help='two city names (default: London Kolkata)')
    parser.add_argument('--centre-a', nargs=2, type=float, metavar=('LAT', 'LON'), help='set the first city centre')
    parser.add_argument('--centre-b', nargs=2, type=float, metavar=('LAT', 'LON'), help='set the second city centre')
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
        for slot, query, coords, color in zip(('a', 'b'), queries, (args.centre_a, args.centre_b), ('#176da7', '#d2632c')):
            name, lat, lon, centre = resolve_city(query, coords, args.cache_dir)
            layer_id = f'city-{slot}'
            if query.casefold() in EXAMPLES and coords is None and not any(c['id'] == query.casefold() for c in cities):
                layer_id = query.casefold()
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
