"""Run from the Hivemind folder: python tests/test_sorting.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app_layout import sort_number, sort_order


def ordered(values, descending=False):
    return [values[i] for i in sort_order(values, descending)]


assert [sort_number(t) for t in ("36,143 (36.14 K)", "2.5 T", "1.20M", "5 *", "500 ⚠", "15 min (stopped)", "5 Tickets")] == [
    36143, 2.5e12, 1.2e6, 5, 500, 15, 5]
amounts = ["36,143 (36.14 K)", "178", "no amount shown", "0 (none in your items)", "—", "1,095"]
assert ordered(amounts) == ["0 (none in your items)", "178", "1,095", "36,143 (36.14 K)", "no amount shown", "—"]
assert ordered(amounts, True) == ["36,143 (36.14 K)", "1,095", "178", "0 (none in your items)", "no amount shown", "—"]
assert ordered(["Medium", "High", "Low"]) == ["Low", "Medium", "High"]
assert ordered(["5-10", "1-10", "1-2"]) == ["1-2", "1-10", "5-10"]
assert ordered(["oil", "", "Glue"]) == ["Glue", "oil", ""] and ordered(["oil", "", "Glue"], True) == ["oil", "Glue", ""]
assert ordered(["★", "", "★"]) == ["", "★", "★"] and ordered(["", "★"], True) == ["★", ""]
assert ordered([]) == []
print("sorting: all good")
