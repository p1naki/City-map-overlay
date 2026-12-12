"""Resolve city centres and cache map features from OpenFreeMap or Overpass."""

import gzip
import hashlib
import json
import os
import ssl
import tempfile
import time
from http.client import HTTPException, IncompleteRead
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .city_tiles import fetch_tiles
from .projection import SCALE, bounds

# Centres of the original downloadable snapshots, used only to recognise their cache files.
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


def cache_path(directory, prefix, key):
    digest = hashlib.sha256(key.encode()).hexdigest()[:20]
    return directory / f'{prefix}-{digest}.json'


def cache_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, separators=(',', ':')).encode())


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


def validate_centre(lat, lon):
    if not (-85.051129 <= lat <= 85.051129 and -180 <= lon <= 180):
        raise ValueError('A centre needs latitude between -85.051129 and 85.051129 and longitude between -180 and 180.')


def resolve_city(query, coordinates, cache):
    if coordinates is not None:
        lat, lon = coordinates
        validate_centre(lat, lon)
        return query, lat, lon, f'{lat:.5f}, {lon:.5f}'

    target = cache_path(cache, 'place', query.casefold())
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
    cache_json(target, city)
    return city


def overpass_query(bbox):
    return f'''[out:json][timeout:90][bbox:{bbox}];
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


def fetch(city, cache):
    endpoint = os.environ.get('OVERPASS_URL')
    bbox = bounds(city)
    if endpoint:
        query = overpass_query(bbox)
        source_key = f'{endpoint} {query}'
    else:
        for key, (_, lat, lon, _) in EXAMPLES.items():
            saved = cache / f'{key}.json'
            if (city['lat'], city['lon']) == (lat, lon) and saved.is_file():
                return json.loads(saved.read_bytes())
        source_key = f'openfreemap-v1 {bbox} {SCALE}'
    target = cache_path(cache, 'features', source_key)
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
    cache_json(target, data)
    print(f"Cached {city['name']}: {len(data['elements']):,} features", flush=True)
    return data
