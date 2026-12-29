"""Run from the Hivemind folder: python tests/test_beesmas_time.py"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from beesmas_time import describe, hours_for, in_days, per_hour
from hivemind import is_beesmas

rates = per_hour({"Gingerbread House", "Snow Machine", "Snowbear"}, 3, {"Snowflake": 50, "Gingerbread Bear": 0})
assert rates == {"Gingerbread Bear": 0.5, "Snowflake": 100}
needed = {"Snowflake": 1029, "Gingerbread Bear": 10, "Ticket": 5, "Oil": 2}
assert hours_for(needed, {"Snowflake": 29, "Gingerbread Bear": 4, "Oil": 2}, rates) == {
    "Snowflake": 10, "Gingerbread Bear": 12, "Ticket": None}
assert hours_for({"Snowflake": 5}, {"Snowflake": None}, per_hour(set(), 1, {"Snowflake": 0})) == {"Snowflake": None}
assert [describe(h) for h in (0.001, 0.5, 1.2, 1234.4)] == ["1 min", "30 min", "1 hour", "1,234 hours"]
assert [in_days(h) for h in (6, 24, 60, 239, 3173)] == ["0.2 days", "1 day", "2.5 days", "10 days", "132 days"]
assert [is_beesmas(date(2026, m, d)) for m, d in ((12, 16), (12, 17), (3, 31), (4, 1))] == [False, True, True, False]
print("beesmas time: all good")
