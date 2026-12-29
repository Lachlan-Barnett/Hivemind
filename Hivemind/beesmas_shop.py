"""Reads the item a Beesmas shop is showing: its name and what it costs, from the shop's text."""
import difflib
import json
import re
from collections import Counter

from PIL import Image, ImageChops, ImageGrab, ImageOps

import bee_ocr
from bss_data import DATA_DIR, DISPLAY_NAMES, GAME_LIST_ORDER, HOW_TO_GET
from honey_tracker import roblox_window

# The part of the game searched for the shop's text, as shares of the window: below the honey counter and clear
# of the chat and Items menu on the left
SEARCH_BOX = (0.18, 0.14, 1.0, 1.0)
ZOOM = 2
SUFFIXES = {"k": 10 ** 3, "m": 10 ** 6, "b": 10 ** 9, "t": 10 ** 12, "q": 10 ** 15}
NUMBER = re.compile(r"[x×]?(\d[\d,.]*)([kmbtq]?)[x×]?", re.IGNORECASE)
DOTTED_THOUSANDS = re.compile(r"\d{1,3}(\.\d{3})+")
DIGIT_LOOKALIKES = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1"})
LOOKS_NUMERIC = re.compile(r"[x×]?[\dOolI|][\dOolI|,.]*[kmbtq]?[x×]?", re.IGNORECASE)
LEADING_LABEL = re.compile(r"^(cost|costs|price|requires?)\s*[:\-]?\s*", re.IGNORECASE)
NOT_A_COST = ("owned", "own", "have", "you have", "level", "lvl", "limit", "stock", "left", "sold", "purchase", "buy",
              "max", "amount", "quantity", "day", "days", "hour", "hours", "min", "mins", "sec", "secs", "per", "bees",
              "gifted", "slots", "%")
NOT_A_NAME = {"purchase", "buy", "cost", "costs", "price", "sold out", "owned", "equip", "equipped", "close", "exit",
              "next", "back", "free", "beesmas"}
NAME_MIN_LETTERS = 3
CATALOG = json.loads((DATA_DIR / "beesmas_2026.json").read_text(encoding="utf-8"))   # launch-day prices from bssmeta.org
NAME_LINES_ABOVE = 12
KNOWN_MATCH = 0.82
KNOWN = ["Honey"] + GAME_LIST_ORDER + [name for name in HOW_TO_GET if name not in GAME_LIST_ORDER and name != "Honey"]
# The reader often drops a long number ("5,000,000,000 Honey" comes out as "Honey"), so a row like that is read
# again on its own, these ways in turn, until the number shows up
REREAD_ZOOMS = (3, 2, 4, 5, 6)
REREAD_REACH = 14
REREAD_PAD = 0.4
REREAD_MAX_WORDS = 4
BW_CUTOFF = 150
BW_BORDER = 16
# Bee Bear's Catalog: a scrolling list of red cards, each with its name on a grey pill at the top left and, in a darker
# box at the bottom right, a picture of each currency with its amount in white over it
CARD_RED, PILL_GREY, COST_RED = (190, 59, 59), (226, 226, 226), (154, 43, 43)
CARD_SLACK = 10
CARD_BLOCK = 8
CARD_MIN_BLOCKS = 100
# Everything on a card is placed by the card's width: the pill from its top, the amounts from its bottom
PILL = (0.02, 0.026, 0.59, 0.1)
AMOUNTS = (0.56, 0.155, 1.0, 0.015)
PILL_SPOT, COST_SPOT = (0.03, 0.062), (0.441, 0.07)
CARD_EDGE_SHARE = 0.4
# Text is read these ways: (how white it must be, zoom). Enough of them have to agree on it
TEXT_READS = ((240, 2), (240, 3), (240, 4), (240, 6), (215, 3), (215, 5))
AMOUNT_AGREE = 3
NAME_AGREE = 2
AMOUNT_GAP = 0.025
AMOUNT = re.compile(r"[xX×*]([\d.,]+)$")

def grab_game():
    """(a photo of the whole game window, None) or (None, why it couldn't be taken)."""
    window = roblox_window()
    if window is None:
        return None, "Roblox isn't open"
    if window.isMinimized:
        return None, "Roblox is minimised"
    left, top = max(window.left, 0), max(window.top, 0)
    right, bottom = window.left + window.width, window.top + window.height
    if right - left < 100 or bottom - top < 100:
        return None, "the Roblox window is too small"
    return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB"), None


def to_number(token):
    match = NUMBER.fullmatch(token)
    if not match:
        return None
    digits, suffix = match.groups()
    if suffix:
        digits = digits.replace(",", "")
        try:
            return round(float(digits) * SUFFIXES[suffix.lower()])
        except ValueError:
            return None
    if DOTTED_THOUSANDS.fullmatch(digits):
        digits = digits.replace(".", "")
    digits = digits.replace(",", "").rstrip(".")
    return int(digits) if digits.isdigit() else None


def number_in(token):
    """The amount a word shows, fixing letters the reader takes for digits, or None if it isn't a number."""
    if not LOOKS_NUMERIC.fullmatch(token):
        return None
    if not any(c.isdigit() for c in token) and token[:1] not in ("x", "×"):
        return None
    head, tail = (token[:-1], token[-1]) if token[-1].lower() in SUFFIXES else (token, "")
    return to_number(head.translate(DIGIT_LOOKALIKES) + tail)


def proper_name(raw):
    """The game's spelling of a resource, or the reading tidied up if it isn't one Hivemind knows."""
    words = re.sub(r"[^A-Za-z'\- ]", " ", raw).split()
    text = " ".join(words)
    if not text:
        return None
    lowered = {name.lower(): name for name in KNOWN}
    lowered.update({shown.lower(): name for name, shown in DISPLAY_NAMES.items()})
    for guess in (text.lower(), text.lower().rstrip("s")):
        if guess in lowered:
            return lowered[guess]
    close = difflib.get_close_matches(text.lower(), list(lowered), n=1, cutoff=KNOWN_MATCH)
    if close:
        return lowered[close[0]]
    # One of something reads "Snowflake" and fifty read "Snowflakes", so both are kept under the one name
    last = words[-1]
    if len(last) > 3 and last.endswith("s") and not last.endswith("ss"):
        words[-1] = last[:-1]
    return " ".join(word[:1].upper() + word[1:] for word in words)


def costs_in(text):
    """Every (resource, amount) a line shows, whether written "x25 Red Extract", "25 Red Extract", several of those
    in a row, or "Honey: 1,000,000"."""
    text = LEADING_LABEL.sub("", text.strip())
    tokens = [t for t in re.split(r"\s+", text.replace("+", " ")) if t]
    numbers = [number_in(t.strip(":")) for t in tokens]
    if not any(n is not None for n in numbers):
        return []
    pairs = []
    if numbers[0] is None and numbers[-1] is not None and sum(n is not None for n in numbers) == 1:
        pairs.append((" ".join(tokens[:-1]).rstrip(":- "), numbers[-1]))
    else:
        for token, number in zip(tokens, numbers):
            if number is not None:
                pairs.append(["", number])
            elif pairs and token.lower() not in ("x", "×"):
                pairs[-1][0] = (pairs[-1][0] + " " + token).strip()
    found = []
    for raw, amount in pairs:
        if amount <= 0 or not raw or raw.lower().startswith(NOT_A_COST) or sum(c.isalpha() for c in raw) < 2:
            continue
        name = proper_name(raw)
        if name:
            found.append((name, amount))
    return found


def is_name(line):
    text = line.text.strip()
    letters = sum(c.isalpha() for c in text)
    return (letters >= NAME_MIN_LETTERS and not any(c.isdigit() for c in text)
            and text.lower().strip(" :!.") not in NOT_A_NAME and letters >= len(text.replace(" ", "")) * 0.7)


def close_to(pixel, colour):
    return all(abs(a - b) <= CARD_SLACK for a, b in zip(pixel, colour))


def white_text(image, lightest):
    r, g, b = image.convert("RGB").split()
    return ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 0 if v >= lightest else 255).convert("RGB")


def catalog_cards(image):
    """(left, top, right, bottom) of each whole item card in view, or None if the catalog isn't open."""
    difference = ImageChops.difference(image, Image.new("RGB", image.size, CARD_RED)).split()
    red = ImageChops.lighter(ImageChops.lighter(*difference[:2]), difference[2]).point(lambda v: 255 if v <= CARD_SLACK else 0)
    blocks = red.resize((image.width // CARD_BLOCK, image.height // CARD_BLOCK), Image.BOX).point(lambda v: 255 if v == 255 else 0)
    if blocks.histogram()[255] < CARD_MIN_BLOCKS:
        return None
    x0, y0, x1, y1 = (edge * CARD_BLOCK for edge in blocks.getbbox())
    x0, y0, x1, y1 = max(0, x0 - CARD_BLOCK), max(0, y0 - CARD_BLOCK), min(image.width, x1 + CARD_BLOCK), min(image.height, y1 + CARD_BLOCK)
    shares = red.crop((x0, y0, x1, y1)).resize((x1 - x0, 1), Image.BOX).getdata()
    solid = [x for x, share in enumerate(shares) if share >= 255 * CARD_EDGE_SHARE]
    if not solid:
        return []
    left, right = x0 + solid[0], x0 + solid[-1] + 1
    width = right - left
    edge = [red.getpixel((left + 2, y)) == 255 for y in range(y0, y1)] + [False]
    cards, top = [], None
    for y, on in enumerate(edge, y0):
        if on and top is None:
            top = y
        elif not on and top is not None:
            pill = round(left + PILL_SPOT[0] * width), round(top + PILL_SPOT[1] * width)
            cost = round(left + COST_SPOT[0] * width), round(y - COST_SPOT[1] * width)
            if (y - top > (PILL[3] + AMOUNTS[1]) * width and close_to(image.getpixel(pill), PILL_GREY)
                    and close_to(image.getpixel(cost), COST_RED)):
                cards.append((left, top, right, y))
            top = None
    return cards


def currency(picture):
    """Which currency's picture this is: a gingerbread bear is brown and a snowflake pale blue, on dark red."""
    brown = blue = 0
    for r, g, b in picture.getdata():
        brown += r > g > b + 25 and g > 80
        blue += b >= r and b > 150 and min(r, g, b) < TEXT_READS[-1][0]
    if max(brown, blue) == 0:
        return None
    return "Gingerbread Bear" if brown > blue else "Snowflake"


def read_catalog(image):
    """Every item in Bee Bear's Catalog whose whole card is in view, as read_shop gives them, or None if the catalog
    isn't open."""
    cards = catalog_cards(image)
    if cards is None:
        return None
    items = []
    for left, top, right, bottom in cards:
        width = right - left
        pill = tuple(round(v) for v in (left + PILL[0] * width, top + PILL[1] * width, left + PILL[2] * width, top + PILL[3] * width))
        area = tuple(round(v) for v in (left + AMOUNTS[0] * width, bottom - AMOUNTS[1] * width, right, bottom - AMOUNTS[3] * width))
        name, costs = read_name(image.crop(pill)), read_costs(image.crop(area), width)
        if name and costs:
            items.append({"name": name, "costs": costs, "marks": [(pill, "name", name), (area, "cost", str(costs))]})
    return items


def readings(picture):
    """What the picture's white text says, read each way in turn."""
    for lightest, zoom in TEXT_READS:
        text = ImageOps.expand(white_text(picture, lightest), BW_BORDER, fill="white")
        yield " ".join(line.text for line in bee_ocr.read_lines(text, zoom))


def read_name(pill):
    """The item's name as the 2026 catalog spells it, or as read if it isn't in there."""
    votes = Counter()
    for text in readings(pill):
        text = tidy_title(text)
        if text:
            votes[next(iter(difflib.get_close_matches(text, CATALOG, n=1, cutoff=KNOWN_MATCH)), text)] += 1
    name, count = max(votes.items(), key=lambda vote: vote[1], default=("", 0))
    return name if count >= NAME_AGREE else None


def read_costs(area, card_width):
    """{currency: amount}, or {} if any amount can't be read for certain."""
    area = area.convert("RGB")
    low = (0, area.height // 2, area.width, area.height)   # the amounts sit below the middle of their pictures
    shares = white_text(area, TEXT_READS[-1][0]).convert("L").crop(low).resize((area.width, 1), Image.BOX).getdata()
    amounts = []
    for x in (x for x, share in enumerate(shares) if share < 255):
        if amounts and x - amounts[-1][1] <= AMOUNT_GAP * card_width:
            amounts[-1][1] = x
        else:
            amounts.append([x, x])
    costs = {}
    for left, right in amounts:
        cell = area.crop((max(0, left - 3), 0, min(area.width, right + 4), area.height))
        kind, amount = currency(cell), read_amount(cell.crop((0, low[1], cell.width, cell.height)))
        if not kind or not amount:
            return {}
        costs[kind] = amount
    return costs


def read_amount(picture):
    votes = Counter()
    for text in readings(picture):
        amount = AMOUNT.match(text.replace(" ", "").translate(DIGIT_LOOKALIKES))
        if amount:
            votes[int(re.sub(r"\D", "", amount.group(1)) or 0)] += 1
    best, count = max(votes.items(), key=lambda vote: vote[1], default=(0, 0))
    return best if count >= AMOUNT_AGREE else None


def read_shop(image):
    """{"name", "costs", "marks"} for the item on show, or None if no item and cost could be found. marks are
    (box, kind, text) for each line read, in the photo's own pixels."""
    w, h = image.size
    box = (round(w * SEARCH_BOX[0]), round(h * SEARCH_BOX[1]), round(w * SEARCH_BOX[2]), round(h * SEARCH_BOX[3]))
    lines = bee_ocr.read_lines(image.crop(box), zoom=ZOOM, offset=box[:2])
    marks, cost_lines, costs = [], [], {}
    left_edge = min((l.box[0] for l in lines if costs_in(l.text)), default=None)
    for line in lines:
        found = costs_in(line.text) or (reread(image, box, line) if lost_number(line, left_edge) else [])
        if found:
            cost_lines.append(line)
            for name, amount in found:
                costs[name] = amount
            marks.append((line.box, "cost", "; ".join(f"{n} {a:,}" for n, a in found)))
    if not costs:
        return {"name": None, "costs": {}, "marks": marks + [(l.box, "other", l.text) for l in lines]}
    # The item's name is the biggest wordy line just above its costs, over the same part of the screen
    first = min(cost_lines, key=lambda l: l.box[1])
    left, right = min(l.box[0] for l in cost_lines), max(l.box[2] for l in cost_lines)
    reach = first.height * NAME_LINES_ABOVE
    width = right - left
    names = [l for l in lines if l not in cost_lines and is_name(l) and first.box[1] - reach <= l.box[1] < first.box[1]
             and l.box[2] >= left - width and l.box[0] <= right + width]
    name = max(names, key=lambda l: (round(l.height), l.box[1]), default=None)
    for line in lines:
        if line is name:
            marks.append((line.box, "name", line.text))
        elif line not in cost_lines:
            marks.append((line.box, "other", line.text))
    return {"name": tidy_title(name.text) if name else None, "costs": costs, "marks": marks}


def lost_number(line, left_edge):
    """Whether a line looks like a cost whose number the reader dropped: a resource Hivemind knows on its own, or a
    short line starting well right of where the other costs start."""
    text = line.text.strip()
    if any(c.isdigit() for c in text) or not 0 < len(text.split()) <= REREAD_MAX_WORDS:
        return False
    if proper_name(text) in KNOWN:
        return True
    return left_edge is not None and line.box[0] - left_edge > line.height


def reread(image, box, line):
    pad = line.height * REREAD_PAD
    crop = image.crop((round(max(box[0], line.box[0] - line.height * REREAD_REACH)), round(line.box[1] - pad),
                       round(line.box[2] + line.height), round(line.box[3] + pad)))
    grey = crop.convert("L")
    contrast = ImageOps.expand(grey.point(lambda v: 0 if v > BW_CUTOFF else 255), BW_BORDER, fill=255).convert("RGB")
    for picture in (crop, contrast):
        for zoom in REREAD_ZOOMS:
            for again in bee_ocr.read_lines(picture, zoom=zoom):
                found = costs_in(again.text)
                if found:
                    return found
    return []


def tidy_title(text):
    return " ".join(text.replace("|", "I").split()).strip(" :.-")
