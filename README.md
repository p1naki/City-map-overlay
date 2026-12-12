# City map overlay

Compare two cities by overlaying their major roads, railways, rivers and canals in an editable SVG. The first city appears in blue and the second in orange. Each map covers about 63 × 46 km, with north up and the same ground scale at the two centres. The distance rings are 10 km apart.

## Install and compare two cities

Use Python 3.11 or later.

```sh
python -m pip install city-map-overlay
city-map-overlay "London" "Kolkata" -o overlay.svg
```

Open `overlay.svg` in a browser to zoom in, or in Inkscape to toggle the two city layers. London and Kolkata have built-in centres at Charing Cross and Esplanade / Dharmatala. [Download the London–Kolkata sample SVG (10 MB)](https://raw.githubusercontent.com/p1naki/City-map-overlay/576e48a418f2fd50df00a63286e5ea3d492563c5/london_kolkata_overlay.svg)

For other city names, the command prints the top city match from Photon and its coordinates. Include a region or country to disambiguate a name.

```sh
city-map-overlay "Paris, France" "Tokyo, Japan" -o paris_tokyo.svg
```

To align two landmarks, give their coordinates in latitude, longitude order. This example aligns Notre-Dame with Tokyo Station.

```sh
city-map-overlay Paris Tokyo --centre-a 48.8530 2.3499 --centre-b 35.6812 139.7671 -o landmarks.svg
```

You can also run `python -m city_map_overlay` with the same arguments.

| Argument | Use |
| --- | --- |
| `CITY CITY` | Supply two names or omit both for London and Kolkata. |
| `--centre-a LAT LON`, `--centre-b LAT LON` | Override either city centre in decimal degrees. |
| `-o PATH`, `--output PATH` | Write an SVG in an existing directory. The default is a filename based on the two cities in the current working directory. |
| `--cache-dir DIR` | Choose where to store and reuse downloads. |
| `-h`, `--help` | Show usage and the default cache location on this computer. |

## Map data and cache

The first comparison downloads vector tiles from OpenFreeMap using the OpenMapTiles schema. Photon supplies coordinates for names without a built-in or explicit centre. Its public server is intended for occasional lookups. For raw OpenStreetMap geometry, set `OVERPASS_URL` to your Overpass interpreter endpoint. The SVG metadata records the tileset or available Overpass timestamp. [Photon](https://github.com/komoot/photon#demo-server) · [OpenFreeMap terms](https://openfreemap.org/tos/) · [OpenMapTiles schema](https://openmaptiles.org/docs/schema/) · [Overpass providers](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)

Map features and city lookups are saved in the operating system's per-user cache. Once both cities are cached, the same comparison works offline. To fetch fresh data, use `--cache-dir` with a new directory.

The Python source uses the MIT license. Map data is © OpenStreetMap contributors and is available under the Open Database License (ODbL). Keep the map attribution visible when sharing or editing an SVG, including the OpenFreeMap and OpenMapTiles credits when using their tiles. [Software license](https://github.com/p1naki/City-map-overlay/blob/main/LICENSE) · [OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)

To report a problem with the CLI or a generated map, [open an issue](https://github.com/p1naki/City-map-overlay/issues).
