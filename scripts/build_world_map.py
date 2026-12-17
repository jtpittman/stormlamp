"""Rebuild the bundled overview with Python 3.13. No network calls at app runtime.

Run from the repository root with "python scripts/build_world_map.py". Pass a
directory containing the five ne_50m_*.geojson files to rebuild without internet.
"""

import argparse
import gzip
import hashlib
import json
import urllib.request
from pathlib import Path

UPSTREAM = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
LAYERS = {
    "admin_0_countries": "3e458fc036ad0a66411f2c1e6cac49c5d7bfb81cb1123bc513b22511a2b7fdeb",
    "admin_1_states_provinces_lines": "72cca93c850d412628a5da4bc5ebfe21ba4d376eb34611bde6b623ee73f0fdcf",
    "rivers_lake_centerlines": "f286e0ce978fde999ca2d7a78c764be08542e19b63cded52b05c12d5173ccc51",
    "lakes": "d350b75978b26fe839b797c2c529b2fb8f47fb3983c03f4964e36d5df9378a52",
    "populated_places_simple": "8e70756b39fae9bcdc1e332bfc510c024c5edd3a13203ffd20092ee37b61d978",
}
OUTPUT = Path("src/stormlamp/static/maps/world.geojson.gz")


def read_layer(layer, directory):
    name = f"ne_50m_{layer}.geojson"
    if directory:
        data = (directory / name).read_bytes()
    else:
        with urllib.request.urlopen(f"{UPSTREAM}/{name}", timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != LAYERS[layer]:
        raise ValueError(f"Unexpected Natural Earth data in {name}")
    # A thousandth of a degree is already finer than this 1:50m overview.
    return json.loads(data, parse_float=lambda value: round(float(value), 3))["features"]


def features(directory):
    for layer in LAYERS:
        for feature in read_layer(layer, directory):
            props = feature["properties"]
            if layer == "admin_0_countries":
                yield {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [props["LABEL_X"], props["LABEL_Y"]]},
                    "properties": {"kind": "country", "name": props["NAME"], "rank": props["MIN_LABEL"]},
                }
                feature["properties"] = {"kind": "land"}
            elif layer == "populated_places_simple":
                feature["properties"] = {"kind": "city", "name": props["name"], "rank": props["min_zoom"]}
            elif layer == "admin_1_states_provinces_lines":
                feature["properties"] = {"kind": "state"}
            elif layer == "lakes":
                feature["properties"] = {"kind": "lake"}
            else:
                if props["featurecla"] == "Lake Centerline":
                    continue
                feature["properties"] = {"kind": "river", "rank": props["min_zoom"]}
            yield feature


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?")
    world = {"type": "FeatureCollection", "features": list(features(parser.parse_args().directory))}
    raw = json.dumps(world, separators=(",", ":"), ensure_ascii=False).encode()
    compressed = gzip.compress(raw, compresslevel=9, mtime=0)
    OUTPUT.write_bytes(compressed)
    print(f"{OUTPUT}  {len(compressed):,} bytes  SHA-256 {hashlib.sha256(compressed).hexdigest()}")
