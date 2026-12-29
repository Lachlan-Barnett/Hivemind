"""Sorts quests into main and Beesmas ones, and works out an order to finish them all in.

Time in the fields can't be cut below what the goals ask for, but goals overlap: pollen from one field counts towards
its colour goals and other quests' goals too. So each field is visited once, for its biggest goal, colour goals only
get their own step for whatever those visits leave, and the quest with the least left to farm goes first."""
import re
from collections import namedtuple

from bss_tables import fmt_honey
from quests import FIELDS, PROGRESS

ALL, MAIN, BEESMAS = "All", "Main", "Beesmas"
# Each quest giver's yearly Beesmas quest, from the wiki. Bee Bear's own quests change every year, so ones that don't
# name him have to be moved to Beesmas by hand on the page.
BEESMAS_WORDS = ("beesmas", "bee bear", "honey wreath", "stockings", "samovar", "snow machine", "honeyday candles",
                 "gingerbread house", "yard art on the lid", "snowbear", "galentine", "nymph hats", "goo years beacon",
                 "party cake", "naughty list")
ANY = "Any"
UNIT = re.compile(r"\b(pollen|goo)\b", re.IGNORECASE)
NOT_FARMED = re.compile(r"\bconvert\b", re.IGNORECASE)
WAITS = re.compile(r"\b(planters?|nectar|puffshrooms?|sprouts?|defeat|kill|plant|harvest)\b", re.IGNORECASE)
QUICK = re.compile(r"\b(use|craft|feed|donate|buy|purchase|spend|give|hatch|share|activate)\b", re.IGNORECASE)
# shortcut: goo is taken to come in 5 times slower than pollen; measure it if the order of goo fields looks wrong
GOO_EFFORT = 5

Quest = namedtuple("Quest", "title goals")
Step = namedtuple("Step", "title detail goals")   # goals: [(quest title, goal text)]


def quests_from(log):
    found = []
    for entry in log:
        if entry.kind == "title":
            found.append(Quest(entry.text, []))
        else:
            if not found:
                found.append(Quest("Other goals", []))
            found[-1].goals.append(entry)
    return found


def kind_of(title, moved=None):
    """MAIN or BEESMAS. moved holds the player's own corrections, by lower-case title."""
    lowered = title.lower().replace("’", "'")
    if moved and lowered in moved:
        return moved[lowered]
    return BEESMAS if any(words in lowered for words in BEESMAS_WORDS) else MAIN


def remaining(goal):
    """How much of the goal is left, or None if its text has no number."""
    counts = PROGRESS.findall(goal.text)
    if counts:
        done, target = (int(re.sub(r"\D", "", part)) for part in counts[-1].split("/"))
        if done <= target:
            return target - done
    number = re.search(r"\d[\d,]*", goal.text)
    return int(number.group().replace(",", "")) if number else None


def _farmed(goal):
    """(where, effort) for a pollen or goo goal: where is a field, a colour or ANY. (None, 0) for any other goal."""
    unit = UNIT.search(goal.text)
    if not unit or NOT_FARMED.search(goal.text):
        return goal.field, 0   # petals or puffshrooms in a named field still mean going there
    return goal.field or goal.colour or ANY, (remaining(goal) or 0) * (GOO_EFFORT if unit.group().lower() == "goo" else 1)


def _counts_in(where, place):
    """Whether farming at place (a field, a colour or ANY) also counts towards a goal set for where."""
    return where == place or where == ANY or (where is not None and where == FIELDS.get(place))


def _short_of(needs, done):
    """What a quest's colour and any-pollen goals still lack after the (place, effort) farming in done."""
    short, done = {}, list(done)
    for where in sorted((w for w in needs if w not in FIELDS), key=lambda w: w == ANY):
        lacking = needs[where] - sum(effort for place, effort in done if _counts_in(where, place))
        if lacking > 0:
            short[where] = lacking
            done.append((where, lacking))
    return short


def _farm_route(needs):
    """needs: one {where: effort} per quest. Returns the places to farm, in order, each once."""
    field_effort = {}
    for need in needs:
        for where, effort in need.items():
            if where in FIELDS:
                field_effort[where] = max(field_effort.get(where, 0), effort)
    route, left = [], [need for need in needs if need]
    while left:
        visited = {place for place, _ in route}

        def still(need):
            fields = [f for f in need if f in FIELDS and f not in visited]
            trips = [(f, field_effort[f]) for f in fields]
            return trips, _short_of(need, route + trips)

        def effort_left(need):
            trips, short = still(need)
            return sum(effort for _, effort in trips) + sum(short.values())

        quest = min(left, key=effort_left)
        trips, short = still(quest)
        if trips:
            route += sorted(trips, key=lambda trip: -sum(_counts_in(w, trip[0]) for need in left for w in need))
        elif short:
            where = next(iter(short))
            ahead = [(f, e) for f, e in field_effort.items() if f not in visited and _counts_in(where, f)]
            if ahead:   # another quest needs a field of this colour anyway, so do both there
                route.append(min(ahead, key=lambda trip: trip[1]))
            else:
                route.append((where, max(_short_of(need, route).get(where, 0) for need in left)))
        else:
            left.remove(quest)
    return route


def _amounts_left(goals):
    """"338.4 M more pollen and 67.3 M more goo": the most any one of these goals still needs of each."""
    most = {}
    for goal in goals:
        unit = UNIT.search(goal.text)
        if unit and remaining(goal):
            most[unit.group().lower()] = max(most.get(unit.group().lower(), 0), remaining(goal))
    return " and ".join(f"{fmt_honey(most[unit])} more {unit}" for unit in ("pollen", "goo") if unit in most)


def make_plan(quests):
    """The steps to finish these quests, in order."""
    finished = [q for q in quests if q.goals and all(g.done for g in q.goals)]
    # Quests with the fewest goals left are listed first in every step
    unfinished = sorted((Quest(q.title, [g for g in q.goals if not g.done]) for q in quests if q not in finished),
                        key=lambda q: len(q.goals))
    needs, waits, quick, rest = [], [], [], []
    for quest in unfinished:
        need = {}
        for goal in quest.goals:
            where, effort = _farmed(goal)
            if where:
                need[where] = max(need.get(where, 0), effort)
            else:
                group = waits if WAITS.search(goal.text) else quick if QUICK.search(goal.text) else rest
                group.append((quest.title, goal.text))
        needs.append(need)

    steps = []
    if finished:
        steps.append(Step("Hand in your finished quests", "Every goal is done, so collect the rewards.",
                          [(q.title, "") for q in finished]))
    if waits:
        steps.append(Step("Start these early", "They grow or respawn while you do everything else.", waits))
    if quick:
        steps.append(Step("Get the quick ones done", "These don't need farming.", quick))
    route = _farm_route(needs)
    for i, (place, _) in enumerate(route):
        before = route[:i]

        def helps(goal):
            where, effort = _farmed(goal)
            covered = where not in FIELDS and before and sum(e for p, e in before if _counts_in(where, p)) >= effort
            return _counts_in(where, place) and not covered

        helped = [(q.title, g) for q in unfinished for g in q.goals if helps(g)]
        here = [g for _, g in helped if _farmed(g)[0] == place]
        title = f"Farm the {place}" if place in FIELDS else "Farm any field" if place == ANY else f"Farm any {place.lower()} field"
        amount = _amounts_left(here)
        if place not in FIELDS and any(_counts_in(place, p) for p, _ in before):
            detail = "Finishes what the fields above leave over."
        else:
            detail = f"Stay until you have {amount}." if amount else ""
        steps.append(Step(title, detail, [(name, goal.text) for name, goal in helped]))
    if rest:
        steps.append(Step("Pick these up as you go", "Tokens, petals and the like, which mostly come while farming.", rest))
    return steps
