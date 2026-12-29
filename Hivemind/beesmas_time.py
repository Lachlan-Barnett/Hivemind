"""Roughly how long the Beesmas shop's costs take to gather, from what the player has unlocked."""

SNOWBEAR = "Snowbear"
# {source: (what it gives, how many an hour)}, from the Bee Swarm Simulator wiki, used every time it's ready
SOURCES = {
    "Gingerbread House": ("Gingerbread Bear", 1 / 2),
    "Onett's Lid Art": ("Gingerbread Bear", 1 / 8),
    "Snow Machine": ("Snowflake", 20 / 2),   # a storm drops about 20 in the field you're standing in
    SNOWBEAR: ("Snowflake", 20 / 1.5),   # for each of its levels
}


def per_hour(unlocked, snowbear_level, extra):
    """{resource: how many an hour}. extra is what the player picks up elsewhere."""
    rates = dict(extra)
    for source in unlocked:
        resource, rate = SOURCES[source]
        rates[resource] = rates.get(resource, 0) + rate * (snowbear_level if source == SNOWBEAR else 1)
    return rates


def hours_for(needed, have, rates):
    """{resource: hours}, leaving out what the player already has enough of. None where nothing gives it."""
    left = {name: amount - (have.get(name) or 0) for name, amount in needed.items()}
    return {name: amount / rates[name] if rates.get(name) else None for name, amount in left.items() if amount > 0}


def in_days(hours):
    days = hours / 24
    text = f"{days:,.0f}" if days >= 10 else f"{days:.1f}".removesuffix(".0")
    return f"{text} day{'' if text == '1' else 's'}"


def describe(hours):
    return f"{max(1, round(hours * 60))} min" if hours < 1 else f"{hours:,.0f} hour{'' if round(hours) == 1 else 's'}"
