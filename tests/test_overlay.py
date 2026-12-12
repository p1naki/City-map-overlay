import gzip
import io
import json
import shutil
import subprocess
import sys
import sysconfig
from urllib.error import HTTPError
from urllib.request import Request
from xml.etree import ElementTree as ET

import mapbox_vector_tile
import pytest

from city_map_overlay import city_tiles
from city_map_overlay import create_overlay as overlay


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected_request(request, **kwargs):
        pytest.fail(f'Unexpected request to {request.full_url}')

    monkeypatch.setattr(overlay, 'urlopen', unexpected_request)
    monkeypatch.delenv('OVERPASS_URL', raising=False)


@pytest.fixture
def saved_cities(tmp_path):
    cache = tmp_path / 'maps'
    cache.mkdir()
    for key, (_, lat, lon, _) in overlay.EXAMPLES.items():
        road = {
            'type': 'way', 'id': 1, 'tags': {'highway': 'primary'},
            'geometry': [{'lat': lat, 'lon': lon}, {'lat': lat + 0.01, 'lon': lon}],
        }
        data = {'tileset': 'fixture', 'elements': [road]}
        (cache / f'{key}.json').write_text(json.dumps(data))
    return cache


def check_example_svg(path):
    root = ET.parse(path).getroot()
    ns = {'s': 'http://www.w3.org/2000/svg', 'i': 'http://www.inkscape.org/namespaces/inkscape'}
    assert root.tag == f'{{{ns["s"]}}}svg'
    layers = root.findall('.//s:g[@i:groupmode="layer"]', ns)
    assert [layer.get('id') for layer in layers] == ['london', 'kolkata']
    for layer in layers:
        assert layer.find('.//s:g[@id="' + layer.get('id') + '-primary"]/s:path', ns) is not None
    credits = {link.get('href'): ''.join(link.itertext()) for link in root.findall('.//s:a', ns)}
    assert credits['https://www.openstreetmap.org/copyright'] == '© OpenStreetMap contributors · ODbL'
    assert credits['https://openfreemap.org/'] == 'OpenFreeMap'
    assert credits['https://openmaptiles.org/'] == '© OpenMapTiles'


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
    subprocess.run([*cmd, '--cache-dir', str(saved_cities)], cwd=tmp_path, check=True)
    check_example_svg(tmp_path / 'london_kolkata_overlay.svg')


@pytest.mark.parametrize('args, code, message', [
    (['One'], 2, 'two city names'),
    (['One', 'Two', 'Three'], 2, 'two city names'),
    ([' ', 'Two'], 2, 'two city names'),
    (['-o', 'map.png'], 2, '.svg'),
    (['--centre-a', 'bad', '0'], 2, 'invalid float'),
    (['--centre-a', '86', '0'], 1, 'latitude'),
    (['--centre-b', '0', '181'], 1, 'longitude'),
])
def test_invalid_cli(args, code, message, capsys):
    with pytest.raises(SystemExit) as caught:
        overlay.main(args)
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
        patch.setattr(overlay, 'urlopen', lookup)
        first = overlay.resolve_city('Example', None, cache)
    assert tuple(first) == ('Example', 51.1, 4.25, 'Belgium')
    assert tuple(overlay.resolve_city('EXAMPLE', None, cache)) == tuple(first)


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

    monkeypatch.setattr(overlay, 'request_json', overpass)
    args = ['A & B', 'C', '--centre-a', '51', '0', '--centre-b', '22', '88',
            '--cache-dir', str(cache), '-o', str(output)]
    overlay.main(args)
    overlay.main(args)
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
        {'lat': 0, 'name': 'Example'}, '0.01,0.01,0.02,0.02', overlay.SCALE,
        lambda *args: payload, lambda *args: {'tiles': [template]},
    )
    road, = result['elements']
    assert result['tileset'] == template
    assert road['tags'] == {'highway': 'primary'}
    assert len(road['geometry']) == 2


def test_unavailable_service_retries_and_leaves_no_output(tmp_path, monkeypatch, capsys):
    sleeps = []

    def unavailable(request, **kwargs):
        raise HTTPError(request.full_url, 503, 'Unavailable', {}, None)

    monkeypatch.setattr(overlay, 'urlopen', unavailable)
    monkeypatch.setattr(overlay.time, 'sleep', sleeps.append)
    output = tmp_path / 'map.svg'
    with pytest.raises(SystemExit) as caught:
        overlay.main(['London', 'Kolkata', '--cache-dir', str(tmp_path / 'cache'), '-o', str(output)])
    assert caught.value.code == 1
    assert '503' in capsys.readouterr().err
    assert sleeps == [2, 4]
    assert list(tmp_path.iterdir()) == []


def test_malformed_json_response(monkeypatch):
    monkeypatch.setattr(overlay, 'request_bytes', lambda *args: b'<html>Unavailable</html>')
    with pytest.raises(RuntimeError, match='Photon did not return JSON'):
        overlay.request_json(Request('https://example.org'), 'Photon', 1)
