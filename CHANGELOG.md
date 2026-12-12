# Changelog

## 0.2.1

- Simplify the SVG layout with a two-city legend and a scale bar at the bottom.

## 0.2.0

- Look up every default city centre with Photon, including London and Kolkata.
  Use `--centre-a LAT LON` or `--centre-b LAT LON` to align specific locations.
- Choose each city's SVG colour with `--colour-a` and `--colour-b` (also
  `--color-a` and `--color-b`). Both accept CSS colour names and hex codes.

## 0.1.0

- First packaged release for Python 3.11 and later. Run the generator with
  `city-map-overlay` or `python -m city_map_overlay`.
- Save SVGs in the working directory by default and reuse downloaded map data
  from the operating system's per-user cache. Existing downloads can be reused
  with `--cache-dir`.
