"""Create an editable SVG comparison from a small, cached OpenStreetMap extract.

Run with Python 3. No third-party packages required. Source HTML maps are unchanged.
"""

import json
import gzip
import math
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
CACHE = ROOT / '.map-data'
OUTPUT = ROOT / 'london_kolkata_overlay.svg'
RADIUS = 6378137
SCALE = 2 * math.pi * RADIUS * math.cos(math.radians(51.5074)) / (256 * 2**11)
WIDTH, HEIGHT = 1440, 1240
LEFT, TOP, MAP_WIDTH, MAP_HEIGHT = 60, 180, 1320, 960
CITIES = [
    {'id': 'london', 'name': 'London', 'lat': 51.5074, 'lon': -0.1278,
     'color': '#176da7', 'centre': 'Charing Cross'},
    {'id': 'kolkata', 'name': 'Kolkata', 'lat': 22.5646, 'lon': 88.352,
     'color': '#d2632c', 'centre': 'Esplanade / Dharmatala'},
]


def mercator(lat, lon):
    return RADIUS * math.radians(lon), RADIUS * math.asinh(math.tan(math.radians(lat)))


def project(city, lat, lon):
    x, y = mercator(lat, lon)
    cx, cy = mercator(city['lat'], city['lon'])
    factor = math.cos(math.radians(city['lat'])) / SCALE
    return MAP_WIDTH / 2 + (x - cx) * factor, MAP_HEIGHT / 2 - (y - cy) * factor


def bounds(city):
    cx, cy = mercator(city['lat'], city['lon'])
    factor = SCALE / math.cos(math.radians(city['lat']))
    # A small margin retains crossing geometries at the clipping boundary.
    dx, dy = (MAP_WIDTH / 2 + 20) * factor, (MAP_HEIGHT / 2 + 20) * factor
    south = math.degrees(math.atan(math.sinh((cy - dy) / RADIUS)))
    north = math.degrees(math.atan(math.sinh((cy + dy) / RADIUS)))
    west, east = math.degrees((cx - dx) / RADIUS), math.degrees((cx + dx) / RADIUS)
    return ','.join(f'{v:.7f}' for v in (south, west, north, east))


def fetch(city):
    CACHE.mkdir(exist_ok=True)
    target = CACHE / f"{city['id']}.json"
    if target.exists():
        return json.loads(target.read_text(encoding='utf-8'))
    bbox = bounds(city)
    query = f'''[out:json][timeout:90];
    (
      way[highway~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"]({bbox});
      way[waterway~"^(river|canal)$"]({bbox});
      way[natural=water][water~"^(river|canal)$"]({bbox});
      relation[natural=water][water~"^(river|canal)$"]({bbox});
      way[waterway=riverbank]({bbox});
      relation[waterway=riverbank]({bbox});
      way[railway=rail][service!~"^(yard|siding|spur)$"]({bbox});
      node[place~"^(city|town|suburb)$"]({bbox});
    );
    out body geom;'''
    (CACHE / f"{city['id']}.overpass").write_text(query, encoding='utf-8')
    print(f"Fetching {city['name']} vector features...", flush=True)
    request = Request('https://overpass-api.de/api/interpreter',
                      data=urlencode({'data': query}).encode(),
                      headers={'User-Agent': 'CityMapOverlay/1.0 (personal SVG comparison)',
                               'Accept-Encoding': 'gzip'})
    with urlopen(request, timeout=115) as response:
        payload = response.read()
        if response.headers.get('Content-Encoding') == 'gzip':
            payload = gzip.decompress(payload)
        data = json.loads(payload)
    if data.get('remark'):
        raise RuntimeError(data['remark'])
    if not data.get('elements'):
        raise RuntimeError(f"No features returned for {city['name']}")
    target.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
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
    for (ax, ay), (bx, by) in zip(ring, ring[1:]):
        if (ay > y) != (by > y) and x < (bx-ax)*(y-ay)/(by-ay)+ax:
            result = not result
    return result


def city_layer(city, data):
    groups = {name: [] for name in ['water', 'banks', 'rivers', 'rail', 'tertiary', 'secondary', 'primary', 'trunk', 'motorway']}
    water_members = {m['ref'] for e in data['elements'] if e['type'] == 'relation'
                     for m in e.get('members', []) if m.get('type') == 'way'}
    for e in data['elements']:
        tags = e.get('tags', {})
        if e['type'] == 'relation':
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
    result = [f'<g id="{city["id"]}" inkscape:groupmode="layer" inkscape:label="{city["name"]}" stroke="{city["color"]}" stroke-linecap="round" stroke-linejoin="round">',
              f'<title>{city["name"]}: {city["centre"]}; {city["lat"]}, {city["lon"]}</title>']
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
    result.append('</g>')
    print(f'{city["name"]} paths: {dict((k, sum(bool(v) for v in values)) for k, values in groups.items())}', flush=True)
    return '\n'.join(result)


def text(x, y, content, size=16, fill='#273340', extra=''):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>{escape(content)}</text>'


def build(datasets):
    cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
    metadata = {'source': 'OpenStreetMap contributors', 'license': 'https://www.openstreetmap.org/copyright',
                'generated_utc': datetime.now(timezone.utc).isoformat(),
                'data_timestamps': {c['id']: d['osm3s']['timestamp_osm_base'] for c, d in zip(CITIES, datasets)},
                'projection': 'Web Mercator, scaled separately by cos(centre latitude) and aligned at supplied centres',
                'metres_per_svg_unit_at_centre': SCALE, 'cities': CITIES,
                'features': 'Main roads through tertiary, railways excluding service tracks, rivers and canals; selected place labels.'}
    svg = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title description">',
           '<title id="title">London and Kolkata — superimposed at the same ground scale</title>',
           '<desc id="description">London in blue and Kolkata in orange, aligned at Charing Cross and Esplanade / Dharmatala. North is up. Roads, railways and waterways are editable SVG paths. Scale matches the original HTML maps at their centres.</desc>',
           '<metadata>' + escape(json.dumps(metadata, ensure_ascii=False)) + '</metadata>',
           f'<defs><clipPath id="map-clip"><rect width="{MAP_WIDTH}" height="{MAP_HEIGHT}"/></clipPath></defs>',
           '<g font-family="Segoe UI, Arial, sans-serif">',
           f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#faf9f6"/>',
           text(60, 49, 'TWO CITIES / ONE SCALE', 13, '#63717b', 'letter-spacing="2.6" font-weight="600"'),
           text(60, 93, 'London + Kolkata', 40, '#152b39', 'font-weight="650"'),
           text(60, 126, 'Centres aligned. North up. The same ground scale as your original maps.', 17, '#566672'),
           '<path d="M850 74h34" stroke="#176da7" stroke-width="5"/>',
           text(898, 80, 'London', 22, '#176da7', 'font-weight="600"'),
           text(898, 106, 'Charing Cross', 14, '#566672'),
           '<path d="M1140 74h34" stroke="#d2632c" stroke-width="5"/>',
           text(1188, 80, 'Kolkata', 22, '#d2632c', 'font-weight="600"'),
           text(1188, 106, 'Esplanade / Dharmatala', 14, '#566672'),
           text(60, 160, 'Main roads · Railways · Rivers and canals', 13, '#63717b'),
           text(1380, 160, f'{MAP_WIDTH*SCALE/1000:.1f} km × {MAP_HEIGHT*SCALE/1000:.1f} km at centre scale', 13, '#63717b', 'text-anchor="end"'),
           f'<g transform="translate({LEFT} {TOP})">',
           f'<rect width="{MAP_WIDTH}" height="{MAP_HEIGHT}" fill="#fffefd"/>',
           '<g clip-path="url(#map-clip)">',
           '<g id="distance-guides" fill="none" stroke="#d4dce0" stroke-width="0.85" stroke-dasharray="4 7">']
    for km in (10, 20, 30):
        svg.append(f'<circle cx="{cx}" cy="{cy}" r="{km*1000/SCALE:.5f}"/>')
    svg.append(f'<path d="M{cx} 0V{MAP_HEIGHT}M0 {cy}H{MAP_WIDTH}" stroke-opacity="0.55"/></g>')
    for city, data in zip(CITIES, datasets):
        svg.append(city_layer(city, data))
    svg.append('</g>')
    svg.extend(place_labels(datasets))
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
        text(1380, 1205, 'Editable vector layers · Selected features', 12, '#74838c', 'text-anchor="end"'),
        '</g></svg>',
    ])
    OUTPUT.write_text('\n'.join(svg), encoding='utf-8')
    print(f'Created {OUTPUT.name}: {OUTPUT.stat().st_size:,} bytes', flush=True)


def place_labels(datasets):
    # Use only source-data coordinates and names; choose a sparse set for legibility.
    wanted = {
        'london': ['Westminster', 'Greenwich', 'Richmond', 'Wembley', 'Croydon', 'Harrow', 'Bromley', 'Romford', 'Ilford', 'Kingston upon Thames', 'Barnet', 'Enfield'],
        'kolkata': ['Howrah', 'Dum Dum', 'Barasat', 'Barrackpore', 'Bally', 'Serampore', 'Rajpur Sonarpur', 'Baruipur', 'Maheshtala', 'New Town', 'Bidhannagar', 'Budge Budge'],
    }
    labels, boxes, found = [], [], set()
    cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
    for city, data in zip(CITIES, datasets):
        candidates = []
        for e in data['elements']:
            if e['type'] != 'node':
                continue
            tags = e.get('tags', {})
            name = tags.get('name:en', tags.get('name', ''))
            if name.casefold() in [s.casefold() for s in wanted[city['id']]]:
                candidates.append((name, e))
        for name, e in candidates:
            if (city['id'], name) in found:
                continue
            x, y = project(city, e['lat'], e['lon'])
            w = len(name) * 7 + 8
            box = (x - 5, y - 15, x + w, y + 5)
            if x < 18 or y < 20 or x + w > MAP_WIDTH - 18 or y > MAP_HEIGHT - 20:
                continue
            if cx - 16 < x < cx + 145 and abs(y-cy) < 32:
                continue
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in boxes):
                continue
            boxes.append(box)
            found.add((city['id'], name))
            labels.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.3" fill="{city["color"]}" stroke="#fffefd"/>')
            labels.append(text(f'{x+6:.2f}', f'{y-4:.2f}', name, 12, city['color'], 'font-weight="600" paint-order="stroke" stroke="#fffefd" stroke-width="3" stroke-linejoin="round"'))
    return ['<g id="place-labels">', *labels, '</g>']


if __name__ == '__main__':
    build([fetch(city) for city in CITIES])
