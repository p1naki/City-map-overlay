import gzip
import io
import json
import shutil
import subprocess
import sys
import sysconfig
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request
from xml.etree import ElementTree as ET

import mapbox_vector_tile
import pytest

from city_map_overlay import city_tiles, map_data
from city_map_overlay.create_overlay import build, main
from city_map_overlay.projection import SCALE


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected_request(request, **kwargs):
        pytest.fail(f'Unexpected request to {request.full_url}')

    monkeypatch.setattr(map_data, 'urlopen', unexpected_request)
    monkeypatch.delenv('OVERPASS_URL', raising=False)


@pytest.fixture
def local_tiles(monkeypatch):
    def tiles(city, *args):
        lat, lon = city['lat'], city['lon']
        road = {
            'type': 'way', 'id': 1, 'tags': {'highway': 'primary'},
            'geometry': [{'lat': lat, 'lon': lon}, {'lat': lat + 0.01, 'lon': lon}],
        }
        place = {'type': 'node', 'id': 2, 'lat': lat + 0.07, 'lon': lon + 0.08,
                 'tags': {'place': 'town', 'name': 'Westminster'}}
        return {'tileset': 'fixture', 'elements': [road, place]}

    monkeypatch.setattr(map_data, 'fetch_tiles', tiles)


@pytest.fixture
def saved_cities(tmp_path, local_tiles):
    cache = tmp_path / 'maps'
    for name, lat, lon in [('London', 51.51, -0.13), ('Kolkata', 22.57, 88.36)]:
        place = map_data.cache_path(cache, 'place', name.casefold())
        map_data.cache_json(place, [name, lat, lon, 'Fixture city centre'])
        map_data.fetch({'name': name, 'lat': lat, 'lon': lon}, cache)
    return cache


def check_example_svg(path, colours):
    root = ET.parse(path).getroot()
    ns = {'s': 'http://www.w3.org/2000/svg', 'i': 'http://www.inkscape.org/namespaces/inkscape'}
    assert root.tag == f'{{{ns["s"]}}}svg'
    layers = root.findall('.//s:g[@i:groupmode="layer"]', ns)
    assert [layer.get('id') for layer in layers] == ['london', 'kolkata']
    assert [layer.get('stroke') for layer in layers] == colours
    cities = json.loads(root.find('s:metadata', ns).text)['cities']
    assert [(c['lat'], c['lon']) for c in cities] == [(51.51, -0.13), (22.57, 88.36)]
    for layer in layers:
        assert layer.find('.//s:g[@id="' + layer.get('id') + '-primary"]/s:path', ns) is not None
    credits = {link.get('href'): ''.join(link.itertext()) for link in root.findall('.//s:a', ns)}
    assert credits['https://www.openstreetmap.org/copyright'] == '© OpenStreetMap contributors · ODbL'
    assert credits['https://openfreemap.org/'] == 'OpenFreeMap'
    assert credits['https://openmaptiles.org/'] == '© OpenMapTiles'
    assert [label.text for label in root.findall('.//s:g[@id="legend"]/s:text', ns)] == ['London', 'Kolkata']
    assert root.find('.//s:g[@id="scale-bar"]/s:text', ns).text == '10 km'
    assert [label.text for label in root.findall('.//s:text', ns) if label.get('id') != 'attribution'] == [
        'London', 'Kolkata', '10 km',
    ]


@pytest.mark.parametrize('module', [False, True], ids=['console-script', 'python-module'])
def test_installed_cli(module, tmp_path, saved_cities):
    if module:
        cmd = [sys.executable, '-m', 'city_map_overlay']
    else:
        exe = shutil.which('city-map-overlay', path=sysconfig.get_path('scripts'))
        assert exe, 'Console script missing from the installed environment'
        cmd = [exe]
    help_result = subprocess.run([*cmd, '--help'], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert '--centre-a' in help_result.stdout
    colour_args = [] if module else ['--colour-a', 'purple']
    subprocess.run([*cmd, *colour_args, '--cache-dir', str(saved_cities)], cwd=tmp_path, check=True)
    first_colour = '#176da7' if module else 'purple'
    check_example_svg(tmp_path / 'london_kolkata_overlay.svg', [first_colour, '#d2632c'])


@pytest.mark.parametrize('args, code, message', [
    (['One'], 2, 'two city names'),
    (['One', 'Two', 'Three'], 2, 'two city names'),
    ([' ', 'Two'], 2, 'two city names'),
    (['-o', 'map.png'], 2, '.svg'),
    (['--centre-a', 'bad', '0'], 2, 'invalid float'),
    (['--centre-a', '86', '0'], 1, 'latitude'),
    (['--centre-b', '0', '181'], 1, 'longitude'),
    (['--colour-a', 'notacolour'], 2, 'CSS colour'),
    (['--color-b', '#fffff'], 2, 'CSS colour'),
])
def test_invalid_cli(args, code, message, capsys):
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code == code
    assert message in capsys.readouterr().err


def test_city_lookup_creates_and_reuses_cache(tmp_path, monkeypatch):
    def lookup(request, **kwargs):
        assert request.full_url.startswith('https://photon.komoot.io/api/?')
        assert 'q=Example' in request.full_url
        assert 'github.com/p1naki/City-map-overlay' in request.get_header('User-agent')
        response = io.BytesIO(gzip.compress(json.dumps({'features': [{
            'geometry': {'coordinates': [4.25, 51.1]},
            'properties': {'name': 'Example', 'country': 'Belgium'},
        }]}).encode()))
        response.headers = {'Content-Encoding': 'gzip'}
        return response

    cache = tmp_path / 'new' / 'cache'
    with monkeypatch.context() as patch:
        patch.setattr(map_data, 'urlopen', lookup)
        first = map_data.resolve_city('Example', None, cache)
    assert tuple(first) == ('Example', 51.1, 4.25, 'Belgium')
    assert tuple(map_data.resolve_city('EXAMPLE', None, cache)) == tuple(first)


@pytest.mark.parametrize('slot, lookup_name', [('a', 'Kolkata'), ('b', 'London')])
def test_coordinate_override_skips_one_lookup_and_sets_layer_colours(tmp_path, local_tiles, monkeypatch, slot, lookup_name):
    queries = []

    def lookup(request, service, timeout):
        name, = parse_qs(urlparse(request.full_url).query)['q']
        queries.append(name)
        return {'features': [{'geometry': {'coordinates': [70, 20]}, 'properties': {'name': name}}]}

    monkeypatch.setattr(map_data, 'request_json', lookup)
    output = tmp_path / 'custom.svg'
    main(['London', 'Kolkata', f'--centre-{slot}', '10', '30', '--colour-a', 'Teal', '--color-b', '#A03',
          '--cache-dir', str(tmp_path / 'maps'), '-o', str(output)])

    assert queries == [lookup_name]
    root = ET.parse(output).getroot()
    cities = json.loads(root.find('{*}metadata').text)['cities']
    for city, colour in zip(cities, ['teal', '#a03']):
        expected = (20, 70) if city['name'] == lookup_name else (10, 30)
        assert (city['lat'], city['lon']) == expected
        assert city['color'] == colour
        assert root.find(f'.//{{*}}g[@id="{city["id"]}"]').get('stroke') == colour
        assert root.find(f'.//{{*}}g[@id="{city["id"]}-water"]').get('fill') == colour
        assert any(label.text == city['name'] and label.get('fill') == colour for label in root.iterfind('.//{*}text'))
        assert f'{city["name"]} in {colour}' in root.find('{*}desc').text


def test_overpass_cache_and_custom_output(tmp_path, monkeypatch):
    cache = tmp_path / 'cache'
    output = tmp_path / 'custom.svg'
    monkeypatch.setenv('OVERPASS_URL', 'https://overpass.example/api/interpreter')
    calls = []

    def overpass(request, service, timeout):
        calls.append(request)
        assert request.full_url == 'https://overpass.example/api/interpreter'
        assert request.data.startswith(b'data=')
        return {'elements': [{'type': 'node', 'id': 1, 'lat': 51, 'lon': 0, 'tags': {}}]}

    monkeypatch.setattr(map_data, 'request_json', overpass)
    args = ['A & B', 'C', '--centre-a', '51', '0', '--centre-b', '22', '88',
            '--cache-dir', str(cache), '-o', str(output)]
    main(args)
    main(args)
    assert len(calls) == 2
    assert len(list(cache.glob('features-*.json'))) == 2
    assert ET.parse(output).getroot().find('{*}title').text.startswith('A & B + C')


def test_vector_tile_decoding():
    payload = mapbox_vector_tile.encode({
        'name': 'transportation',
        'features': [{'geometry': 'LINESTRING (100 100, 200 200)', 'properties': {'class': 'primary'}}],
    })
    template = 'https://tiles.example/{z}/{x}/{y}.pbf'
    result = city_tiles.fetch_tiles(
        {'lat': 0, 'name': 'Example'}, '0.01,0.01,0.02,0.02', SCALE,
        lambda *args: payload, lambda *args: {'tiles': [template]},
    )
    road, = result['elements']
    assert result['tileset'] == template
    assert road['tags'] == {'highway': 'primary'}
    assert len(road['geometry']) == 2


def test_compound_roads_and_closed_water(tmp_path):
    city = {'id': 'city-a', 'name': 'A', 'lat': 0, 'lon': 0, 'centre': 'Origin', 'color': 'blue'}
    origin = {'lat': 0, 'lon': 0}
    east = {'lat': 0, 'lon': 0.01}
    north = {'lat': 0.01, 'lon': 0}
    elements = [
        {'type': 'way', 'id': 1, 'tags': {'highway': 'primary_link'}, 'geometry': [origin, east]},
        {'type': 'way', 'id': 2, 'tags': {'highway': 'primary'}, 'geometry': [east, north]},
        {'type': 'way', 'id': 3, 'tags': {'natural': 'water', 'name': 'Pond & marsh'},
         'geometry': [origin, east, north, origin]},
    ]
    output = tmp_path / 'paths.svg'
    build([city, {**city, 'id': 'city-b'}], [{'elements': elements}, {'elements': []}], output)
    root = ET.parse(output).getroot()
    road, = root.findall('.//{*}g[@id="city-a-primary"]/{*}path')
    assert road.get('d').count('M') == 2
    water, = root.findall('.//{*}g[@id="city-a-water"]/{*}path')
    assert water.get('d').endswith('Z')
    assert water.find('{*}title').text == 'Pond & marsh'


def test_unavailable_service_retries_and_leaves_no_output(tmp_path, monkeypatch, capsys):
    sleeps = []

    def unavailable(request, **kwargs):
        raise HTTPError(request.full_url, 503, 'Unavailable', {}, None)

    monkeypatch.setattr(map_data, 'urlopen', unavailable)
    monkeypatch.setattr(map_data.time, 'sleep', sleeps.append)
    output = tmp_path / 'map.svg'
    with pytest.raises(SystemExit) as caught:
        main(['London', 'Kolkata', '--cache-dir', str(tmp_path / 'cache'), '-o', str(output)])
    assert caught.value.code == 1
    assert '503' in capsys.readouterr().err
    assert sleeps == [2, 4]
    assert list(tmp_path.iterdir()) == []


def test_malformed_json_response(monkeypatch):
    monkeypatch.setattr(map_data, 'request_bytes', lambda *args: b'<html>Unavailable</html>')
    with pytest.raises(RuntimeError, match='Photon did not return JSON'):
        map_data.request_json(Request('https://example.org'), 'Photon', 1)
