"""Run from the Hivemind folder: python tests/test_amulets.py"""
import sys
from math import isclose
from pathlib import Path

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))

from PIL import Image

from amulet_scan import read_worn
from amulets import AMULET_TYPES, amulet_kind, family

for kind in AMULET_TYPES:
    assert amulet_kind(f"New {kind}!") == kind
assert amulet_kind("Ant Amulet") == "Ant Amulet" and family("Gold Ant Amulet") == "Ant Amulet" == family("Ant Amulet")
pictures = {path.stem for path in (HERE / "templates" / "amulets").glob("*.webp")}
assert pictures == {kind for kind in AMULET_TYPES if kind != family(kind)} | {"Moon Amulet", "King Beetle Amulet"}

# The box the game shows when you hover an amulet you're wearing
worn = read_worn(Image.open(HERE / "tests" / "pictures" / "amulet_worn.png").convert("RGB"))
wanted = {"Capacity": 1.5, "Gather Amount": 0.56, "White Pollen": 0.61, "Critical Chance": 0.06, "Instant Conversion": 0.11,
          "Bee Ability Rate": 0.04}
assert worn.kind == "Supreme Star Amulet" and worn.passives == ["Pop Star", "Guiding Star"], worn
assert len(worn.stats) == len(wanted) and all(isclose(stat.value, wanted[stat.name]) for stat in worn.stats), worn
print("amulets: all good")
