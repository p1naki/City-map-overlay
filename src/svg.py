"""Render the two city layers, distance guides and attribution as editable SVG."""

import json
from datetime import UTC, datetime
from html import escape
from itertools import pairwise

from .colours import DEFAULT_A, DEFAULT_B
from .projection import MAP_HEIGHT, MAP_WIDTH, SCALE, project

WIDTH, HEIGHT = 1440, 1240
LEFT, TOP = 60, 180

LAYER_STYLES = {
    'water': 'fill="{color}" fill-opacity="0.20" stroke="{color}" stroke-opacity="0.6" stroke-width="0.7"',
    'banks': 'fill="none" stroke-width="0.75" stroke-opacity="0.65"',
    'rivers': 'fill="none" stroke-width="1.4" stroke-opacity="0.72"',
    'rail': 'fill="none" stroke-width="0.65" stroke-opacity="0.36" stroke-dasharray="3 2"',
    'tertiary': 'fill="none" stroke-width="0.60" stroke-opacity="0.40"',
    'secondary': 'fill="none" stroke-width="0.85" stroke-opacity="0.60"',
    'primary': 'fill="none" stroke-width="1.10" stroke-opacity="0.77"',
    'trunk': 'fill="none" stroke-width="1.65" stroke-opacity="0.88"',
    'motorway': 'fill="none" stroke-width="1.90" stroke-opacity="0.88"',
}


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


def feature_path_data(city, element, close=False):
    parts = []
    for segment in segments(element.get('geometry', [])):
        coords = points(city, segment)
        if visible(coords):
            parts.append(path_data(coords, close and segment[0] == segment[-1]))
    return ' '.join(parts)


def feature_path(city, element, close=False):
    outline = feature_path_data(city, element, close)
    if not outline:
        return ''
    tags = element.get('tags', {})
    title = escape(tags.get('name:en') or tags.get('name', ''))
    return f'<path d="{outline}"><title>{title}</title></path>'


def inside(point, ring):
    x, y = point
    result = False
    for (ax, ay), (bx, by) in pairwise(ring):
        if (ay > y) != (by > y) and x < (bx-ax)*(y-ay)/(by-ay)+ax:
            result = not result
    return result


def relation_water_path(city, relation):
    members = relation.get('members', [])
    outer = rings(member for member in members if member.get('role', '') in ('outer', ''))
    inner = rings(member for member in members if member.get('role') == 'inner')
    complete = outer + [ring for ring in inner if any(inside(ring[0], boundary) for boundary in outer)]
    projected = ([project(city, *point) for point in ring] for ring in complete)
    outline = ' '.join(path_data(coords, close=True) for coords in projected if visible(coords))
    if not outline:
        return ''
    tags = relation.get('tags', {})
    title = escape(tags.get('name:en', tags.get('name', 'River area')))
    return f'<path d="{outline}" fill-rule="evenodd"><title>{title}</title></path>'


def way_layer(way, water_members):
    tags = way.get('tags', {})
    if tags.get('highway'):
        return tags['highway'].removesuffix('_link')
    if tags.get('railway') == 'rail':
        return 'rail'
    if tags.get('waterway') in ('river', 'canal'):
        return 'rivers'
    if way['id'] in water_members:
        return None
    geometry = way.get('geometry', [])
    if geometry and all(geometry) and geometry[0] == geometry[-1]:
        return 'water'
    return 'banks'


def group_paths(city, elements):
    groups = {name: [] for name in LAYER_STYLES}
    water_members = {
        member['ref'] for element in elements if element['type'] == 'relation'
        for member in element.get('members', []) if member.get('type') == 'way'
    }
    for element in elements:
        if element['type'] == 'polygon':
            outline = ' '.join(path_data(points(city, ring), close=True) for ring in element['rings'])
            groups['water'].append(f'<path d="{outline}" fill-rule="evenodd"/>')
        elif element['type'] == 'relation':
            if water := relation_water_path(city, element):
                groups['water'].append(water)
            for member in element.get('members', []):
                if member.get('type') == 'way' and (bank := feature_path_data(city, member)):
                    groups['banks'].append(bank)
        elif element['type'] == 'way':
            layer = way_layer(element, water_members)
            if layer not in groups:
                continue
            if layer == 'water':
                close = not element.get('tags', {}).get('highway')
                path = feature_path(city, element, close=close)
            else:
                path = feature_path_data(city, element)
            if path:
                groups[layer].append(path)
    return groups


def city_layer(city, data, labels):
    groups = group_paths(city, data['elements'])
    result = [f'<g id="{city["id"]}" inkscape:groupmode="layer" inkscape:label="{escape(city["name"])}" stroke="{city["color"]}" stroke-linecap="round" stroke-linejoin="round">',
              f'<title>{escape(city["name"])}: {escape(city["centre"])}; {city["lat"]}, {city["lon"]}</title>']
    for name, paths in groups.items():
        style = LAYER_STYLES[name].format(color=city['color'])
        result.append(f'<g id="{city["id"]}-{name}" {style}>')
        if name == 'water':
            result.extend(paths)
        elif paths:
            # One compound path per line layer keeps large maps editable.
            result.append(f'<path d="{" ".join(paths)}"/>')
        result.append('</g>')
    result.extend([f'<g id="{city["id"]}-labels" stroke="none">', *labels, '</g>', '</g>'])
    counts = {name: len(paths) for name, paths in groups.items()}
    print(f'{city["name"]} paths: {counts}', flush=True)
    return '\n'.join(result)


def text(x, y, content, size=16, fill='#273340', extra='', max_width=None):
    if max_width and len(content) * size * 0.65 > max_width:
        extra += f' textLength="{max_width}" lengthAdjust="spacingAndGlyphs"'
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>{escape(content)}</text>'


def render_svg(cities, datasets):
    cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
    first, second = cities
    title = f'{first["name"]} + {second["name"]}'
    names = {DEFAULT_A: 'blue', DEFAULT_B: 'orange'}
    first_colour = names.get(first['color'], first['color'])
    second_colour = names.get(second['color'], second['color'])
    description = (f'{first["name"]} in {first_colour} ({first["centre"]}) and {second["name"]} in {second_colour} '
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
    return '\n'.join(svg)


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
