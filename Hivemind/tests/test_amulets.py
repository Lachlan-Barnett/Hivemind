"""Run from the Hivemind folder: python tests/test_amulets.py"""
import sys
from pathlib import Path

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))

from amulets import AMULET_TYPES, amulet_kind, family

for kind in AMULET_TYPES:
    assert amulet_kind(f"New {kind}!") == kind
assert amulet_kind("Ant Amulet") == "Ant Amulet" and family("Gold Ant Amulet") == "Ant Amulet" == family("Ant Amulet")
pictures = {path.stem for path in (HERE / "templates" / "amulets").glob("*.webp")}
assert pictures == {kind for kind in AMULET_TYPES if kind != family(kind)} | {"Moon Amulet", "King Beetle Amulet"}
print("amulets: all good")
