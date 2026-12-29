"""Run from the Hivemind folder: python tests/test_quest_plan.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from PIL import Image, ImageDraw

import quest_panel
from quest_plan import BEESMAS, MAIN, Quest, kind_of, make_plan, quests_from, remaining
from quests import Entry, colour_in, field_in


def goal(text, done=False):
    return Entry("goal", text, done, field_in(text), colour_in(text))


def title(text):
    return Entry("title", text, False, None, None)


def steps(*log):
    return make_plan(quests_from(log))


assert field_in("Collect 5 Pollen from the stump Field.") == "Stump Field"
assert field_in("Collect 5 Pollen from the Pepper tatch.") == "Pepper Patch"
assert [field_in(t) for t in ("Collect 500 Sunflower Seeds.", "Defeat 10 Spiders.", "Collect 9 Goo from Red Flowers.")] == [None] * 3
assert colour_in("Collect 9 Goo from Red Flowers.") == "Red" and colour_in("Collect 9 Blue Pollen.") == "Blue"
assert remaining(goal("Collect 400,000,000 Pollen from the Pepper Patch. 61,569,858/400,000,000")) == 338430142
assert remaining(goal("Collect 27,500 Honey Tokens")) == 27500 and remaining(goal("Find it")) is None

assert kind_of(Quest("Black Bear's Honey Wreath", [])) == kind_of(Quest("Polar Bear's Beesmas Feast", [])) == BEESMAS
assert kind_of(Quest("Honey Bee's Honey Hunt", [])) == kind_of(Quest("Brown Bear: White-Pepp-Pinap", [])) == MAIN
assert kind_of(Quest("The Long Haul", []), {"the long haul": BEESMAS}) == BEESMAS
assert kind_of(Quest("A New One", [], True)) == BEESMAS and kind_of(Quest("A New One", [], True), {"a new one": MAIN}) == MAIN

# Main and Beesmas quests are found by the colours the game draws them in, and one cut off by the log's edge isn't whole.
log = Image.new("RGB", (864, 1080), (30, 90, 40))
draw = ImageDraw.Draw(log)
for box, colour in (((0, 193, 305, 992), quest_panel.PANEL), ((0, 193, 305, 208), quest_panel.TITLE),
                    ((9, 218, 296, 257), (244, 108, 85)), ((0, 300, 305, 329), quest_panel.FESTIVE_TITLE),
                    ((45, 306, 260, 322), (225, 225, 225)), ((0, 330, 305, 600), quest_panel.FESTIVE_PANEL),
                    ((9, 340, 296, 379), (127, 213, 123)), ((9, 390, 296, 429), (244, 108, 85)),
                    ((0, 640, 305, 669), quest_panel.TITLE)):
    draw.rectangle(box, fill=colour)
found = [(p.kind, p.box[1], p.whole, p.done, p.festive) for p in quest_panel.find_pieces(log)]
assert found == [("title", 193, False, False, False), ("goal", 218, True, False, False), ("title", 300, True, False, True),
                 ("goal", 340, True, True, False), ("goal", 390, True, False, False), ("title", 640, True, False, False)], found

# Every kind of step, in order. The smaller field goes first, and a finished quest is handed in.
plan = steps(title("Big"), goal("Collect 900 Pollen from the Rose Field. 0/900"), goal("Use 10 Hard Waxes. 0/10"),
             title("Small"), goal("Collect 100 Pollen from the Bamboo Field. 0/100"), goal("Defeat 4 Ants. 0/4"),
             title("Done"), goal("Collect 5 White Pollen. Complete!", True),
             title("Tokens"), goal("Collect 50 Honey Tokens. 0/50"))
assert [s.title for s in plan] == ["Hand in your finished quests", "Start these early", "Get the quick ones done",
                                   "Farm the Bamboo Field", "Farm the Rose Field", "Pick these up as you go"], plan

# A colour goal is covered by a field another quest needs, so it gets no step of its own...
farm = steps(title("A"), goal("Collect 500 Blue Pollen. 0/500"),
             title("B"), goal("Collect 800 Pollen from the Bamboo Field. 0/800"))
assert [s.title for s in farm] == ["Farm the Bamboo Field"] and len(farm[0].goals) == 2, farm
# ...unless the field doesn't cover all of it. Any-pollen goals count everywhere.
farm = steps(title("A"), goal("Collect 900 Blue Pollen. 0/900"), goal("Collect 1,000 Pollen. 0/1,000"),
             title("B"), goal("Collect 800 Pollen from the Bamboo Field. 0/800"))
assert [s.title for s in farm] == ["Farm the Bamboo Field", "Farm any blue field", "Farm any field"], farm
# Two quests wanting the same field share one visit.
farm = steps(title("A"), goal("Collect 5 Goo from the Rose Field. 0/5"),
             title("B"), goal("Collect 800 Pollen from the Rose Field. 0/800"))
assert len(farm) == 1 and farm[0].detail == "Stay until you have 800 more pollen and 5 more goo.", farm
# A colour goal an earlier field finished isn't listed again under a later one, and an amount shows when no field came first.
farm = steps(title("A"), goal("Collect 50 Goo from Red Flowers. 0/50"), goal("Collect 300 Pollen from the Rose Field. 0/300"),
             title("B"), goal("Collect 800 Pollen from the Pepper Patch. 0/800"))
assert [len(s.goals) for s in farm] == [2, 1], farm
assert steps(title("A"), goal("Collect 2,500 White Pollen. 100/2,500"))[0].detail == "Stay until you have 2.4 K more pollen."
assert make_plan([]) == []
print("quest plan: all good")
