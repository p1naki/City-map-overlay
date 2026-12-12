# City map overlay

City map overlay compares two cities by aligning their centres and drawing their major roads, railways, rivers and canals at the same ground scale. The editable SVG contains one layer per city. The map spans approximately 63 × 46 km at the centre scale, with north at the top and distance rings at 10 km intervals.

## Installation

The package requires Python 3.11 or later.

```sh
python -m pip install city-map-overlay
```

## Usage

```sh
city-map-overlay London Kolkata -o overlay.svg
```

This command writes `overlay.svg` in the current directory. The file opens in a browser or in a vector editor such as Inkscape, where each city layer can be edited or hidden independently. The module command `python -m city_map_overlay` accepts the same arguments. [London–Kolkata sample aligned at landmarks (SVG, 10 MB)](https://raw.githubusercontent.com/p1naki/City-map-overlay/576e48a418f2fd50df00a63286e5ea3d492563c5/london_kolkata_overlay.svg)

## Centres and colours

By default, Photon resolves each city name to a centre, and the command prints the matched location and coordinates. A region or country helps distinguish places with the same name. This example uses the geocoded centres and draws Paris in teal and Tokyo in burgundy.

```sh
city-map-overlay "Paris, France" "Tokyo, Japan" --colour-a teal --colour-b "#903060" -o paris_tokyo.svg
```

Coordinates override the lookup for the corresponding city. Each pair gives latitude followed by longitude in decimal degrees. These coordinates align Notre-Dame in Paris with Tokyo Station.

```sh
city-map-overlay Paris Tokyo --centre-a 48.8530 2.3499 --centre-b 35.6812 139.7671 -o landmarks.svg
```

## Command reference

| Argument | Behaviour |
| --- | --- |
| `CITY CITY` | Names of the first and second cities. Omitting both selects London and Kolkata. |
| `--centre-a LAT LON`, `--centre-b LAT LON` | Sets the centre of the first or second city independently. |
| `--colour-a COLOUR`, `--colour-b COLOUR` | Accepts a CSS colour name or a quoted hex code. The defaults are blue (`#176da7`) and orange (`#d2632c`), respectively. The aliases are `--color-a` and `--color-b`. |
| `-o PATH`, `--output PATH` | Writes a `.svg` file in an existing directory. The default path uses the current directory and a filename based on the city pair. |
| `--cache-dir DIR` | Sets the directory for city lookups and map features. |
| `-h`, `--help` | Displays the command syntax and the default cache path. |

## Map data

OpenFreeMap supplies vector tiles based on the OpenMapTiles schema. For cities without an explicit centre, Photon supplies the coordinates. Its public server is intended for occasional lookups. Setting `OVERPASS_URL` to an Overpass interpreter endpoint selects raw OpenStreetMap geometry. The SVG metadata identifies the tileset or, when available, the Overpass data timestamp. [OpenFreeMap terms](https://openfreemap.org/tos/) · [OpenMapTiles schema](https://openmaptiles.org/docs/schema/) · [Photon](https://github.com/komoot/photon) · [Overpass providers](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)

The first comparison saves city lookups and map features in the operating system’s cache for the current user. Once the cache contains both cities, the same comparison runs offline. Changing the layer colours reuses the cached data. An empty cache directory triggers a fresh download.

## Licence and attribution

The MIT licence covers the source code. Map data is © OpenStreetMap contributors and is available under the Open Database License (ODbL). Shared or edited maps require visible attribution to OpenStreetMap contributors. Maps drawn from OpenFreeMap tiles also carry the OpenFreeMap and OpenMapTiles credits. [Software licence](https://github.com/p1naki/City-map-overlay/blob/main/LICENSE) · [OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)

Problems with the command or its output can be reported in the [issue tracker](https://github.com/p1naki/City-map-overlay/issues).
