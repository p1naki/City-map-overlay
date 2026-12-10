# City map overlay

Compare two cities by overlaying their major roads, railways, rivers and canals in an editable SVG. The first city appears in blue and the second in orange. Each map covers about 63 × 46 km, with north up and the same ground scale at the two centres. The 10 km rings let you compare how far features lie from each centre.

## Compare two cities

From the repository directory, install the vector-tile reader, then give the two cities to the generator. Use Python 3.9 or later.

```sh
python -m pip install -r requirements.txt
python create_overlay.py "Paris, France" "Tokyo, Japan" -o paris_tokyo.svg
```

Open `paris_tokyo.svg` in a browser to zoom in, or open it in Inkscape to toggle the two city layers. Omit `-o` to save beside the script using a filename based on the pair.

City names use the top city match from Photon. Include the region or country for names such as “Cambridge”. The command prints both matched locations and their coordinates. To align particular landmarks, pass the latitude and longitude for either centre. For example, this aligns Notre-Dame with Tokyo Station.

```sh
python create_overlay.py Paris Tokyo --centre-a 48.8530 2.3499 --centre-b 35.6812 139.7671 -o landmarks.svg
```

The first comparison downloads city locations from Photon and map features from OpenFreeMap. The generator records the tileset used in the SVG metadata. Subsequent runs with the same inputs reuse local downloads in `.map-data/cache/`. Use `--cache-dir` to choose another directory. [Photon city search](https://photon.komoot.io/) · [OpenFreeMap](https://openfreemap.org/) · [OpenMapTiles schema](https://openmaptiles.org/docs/schema/)

To use raw OpenStreetMap geometry from your own Overpass provider, set `OVERPASS_URL` to its interpreter endpoint before running the command. This mode uses only the Python standard library. [Overpass providers](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)

## London and Kolkata example

The [example SVG](./london_kolkata_overlay.svg) aligns Charing Cross in London with Esplanade / Dharmatala in Kolkata. To regenerate it offline from the included 5 September 2026 OpenStreetMap extracts, run the script without arguments. This example uses only the Python standard library.

```sh
python create_overlay.py
```

Map data © OpenStreetMap contributors, available under the Open Database License. [OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)
