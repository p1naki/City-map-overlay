"""Read the roads, railways, waterways and places used by the overlay from OpenMapTiles."""

import math
from urllib.request import Request

import mapbox_vector_tile
from shapely import make_valid
from shapely.affinity import affine_transform
from shapely.geometry import box, shape
from shapely.ops import unary_union

from .projection import RADIUS


def pieces(geometry, kind):
    if geometry.is_empty:
        return
    if geometry.geom_type == kind:
        yield geometry
    elif hasattr(geometry, 'geoms'):
        for child in geometry.geoms:
            yield from pieces(child, kind)


def tiles_in_bounds(south, west, north, east, count):
    def row(lat):
        mercator = math.asinh(math.tan(math.radians(lat)))
        return max(0, min(count - 1, math.floor((1 - mercator / math.pi) * count / 2)))

    left = math.floor((west + 180) / 360 * count)
    right = math.floor((east + 180) / 360 * count)
    if east < west:
        right += count
    for y in range(row(north), row(south) + 1):
        for x in range(left, right + 1):
            yield x, y


def feature_tags(layer, props):
    kind = props.get('class')
    if layer == 'transportation':
        if kind in ('motorway', 'trunk', 'primary', 'secondary', 'tertiary'):
            return {'highway': kind}
        if kind == 'rail' and props.get('subclass') in ('rail', None) and props.get('service') not in ('yard', 'siding', 'spur'):
            return {'railway': 'rail'}
    elif layer in ('water', 'waterway') and kind in ('river', 'canal'):
        return {'waterway': kind}
    elif layer == 'place' and kind in ('city', 'town', 'suburb'):
        return {'place': kind, 'name': props.get('name:en') or props.get('name') or ''}
    return None


def tile_features(payload, x, y):
    decoded = mapbox_vector_tile.decode(payload, default_options={'y_coord_down': True})
    for layer in ('transportation', 'waterway', 'water', 'place'):
        if layer not in decoded:
            continue
        extent = decoded[layer]['extent']
        tile_box = box(0, 0, extent, extent)
        for feature in decoded[layer]['features']:
            tags = feature_tags(layer, feature['properties'])
            if not tags:
                continue
            # Clip the tiles' overlapping buffers before joining adjacent tiles.
            geom = shape(feature['geometry'])
            if not geom.is_valid:
                geom = make_valid(geom)
            geom = geom.intersection(tile_box)
            world = affine_transform(geom, (1 / extent, 0, 0, 1 / extent, x, y))
            yield layer, tags, world


def fetch_tiles(city, bbox, scale, request_bytes, request_json):
    # Match the tile resolution to the ground scale at this city's latitude.
    circumference = 2 * math.pi * RADIUS * math.cos(math.radians(city['lat']))
    zoom = max(0, min(14, round(math.log2(circumference / (256 * scale)))))
    count = 2 ** zoom
    tilejson = request_json(Request('https://tiles.openfreemap.org/planet'), 'OpenFreeMap tile index', 30)
    template = tilejson['tiles'][0]
    elements, water = [], []
    downloaded = 0

    def point(x, y):
        return {'lon': (x / count * 360) % 360 - 180,
                'lat': math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / count))))}

    for x, y in tiles_in_bounds(*map(float, bbox.split(',')), count):
        url = template.format(z=zoom, x=x % count, y=y)
        try:
            payload = request_bytes(Request(url), 'OpenFreeMap tile', 45)
        except RuntimeError as error:
            # The tile index is sparse over open water.
            if getattr(error.__cause__, 'code', None) == 404:
                continue
            raise
        if not payload:
            continue
        downloaded += len(payload)
        if downloaded > 25_000_000:
            raise RuntimeError('Tile download limit reached. Set OVERPASS_URL to use an Overpass provider for this area.')
        for layer, tags, world in tile_features(payload, x, y):
            if layer == 'water':
                water.extend(pieces(world, 'Polygon'))
            elif layer == 'place':
                for p in pieces(world, 'Point'):
                    elements.append(dict(type='node', id=len(elements), tags=tags, **point(p.x, p.y)))
            else:
                for line in pieces(world, 'LineString'):
                    elements.append({'type': 'way', 'id': len(elements), 'tags': tags,
                                     'geometry': [point(*p) for p in line.coords]})

    for polygon in pieces(unary_union(water), 'Polygon'):
        rings = [polygon.exterior, *polygon.interiors]
        elements.append({'type': 'polygon', 'rings': [[point(*p) for p in ring.coords] for ring in rings]})
    if not elements:
        raise ValueError(f"No mapped features found near {city['name']}. Check the centre or try another place.")
    return {'tileset': template, 'elements': elements}
