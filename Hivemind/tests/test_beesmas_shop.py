"""Run from the Hivemind folder: python tests/test_beesmas_shop.py"""
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from PIL import Image

from beesmas_shop import read_catalog

# Present is whole; Moondust Bundle below it is cut off, so it has to wait until it's scrolled into view
shop = Image.open(HERE / "pictures" / "beesmas_catalog.png").convert("RGB")
assert [(item["name"], item["costs"]) for item in read_catalog(shop)] == [("Present", {"Snowflake": 250, "Gingerbread Bear": 10})]
assert read_catalog(Image.new("RGB", (800, 600), (150, 30, 30))) is None
print("beesmas shop: all good")
