# London + Kolkata

This editable map overlays London's major roads, railways and waterways in blue with Kolkata's in orange. Charing Cross and Esplanade / Dharmatala share the centre of the map. North is up, and both cities use the same ground scale at the centre.

Download the [SVG map](./london_kolkata_overlay.svg) and open it in a browser to zoom in. In Inkscape, toggle the London and Kolkata layers to explore either city on its own.

## Regenerate the map

From the repository directory, run the following command with Python 3.9 or later. The generator uses only the standard library.

```sh
python create_overlay.py
```

The script reads the city extracts in `.map-data/` and writes `london_kolkata_overlay.svg`. The included extracts are from 5 September 2026 and allow an offline rebuild. If a city's JSON extract is missing, the script requests fresh data from the Overpass API.

Map data © OpenStreetMap contributors, available under the Open Database License. [OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)
