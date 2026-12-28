from difflib import get_close_matches

from bss_data import GAME_LIST_ORDER, HOW_TO_GET, RECIPES
from bss_preview import PreviewWindow
from bss_prompt import Cancelled, read_line
from bss_inventory_match import (
    DIGIT_TEMPLATE_DIR, EXTRA_TEMPLATE_SEPARATOR, FULL_NAME_BAND_MIN_HEIGHT, NAME_TEMPLATE_DIR,
    REFERENCE_CARD_WIDTH, band_difference, digit_differences, digit_picture, load_digit_templates,
    name_band, parse_quantity, quantity_glyphs, template_item_name, to_template_height,
)

GLYPH_FILE_NAMES = {"/": "slash"}
LEARN_MIN_DISTANCE_TO_OTHERS = 10
NAME_ZOOM = 3


SAME_UNKNOWN_MAX_DIFF = 3.0


def known_item_names():
    names = set(GAME_LIST_ORDER) | set(HOW_TO_GET) | set(RECIPES)
    names |= {ing for recipe in RECIPES.values() for ing, _ in recipe}
    return sorted(names)


def known_names():
    """Every item name the app knows, by its lower-case spelling."""
    names = set(known_item_names()) | {template_item_name(p.stem) for p in NAME_TEMPLATE_DIR.glob("*.png")}
    return {name.lower(): name for name in names}


def match_known(text):
    """The item this text names. One slip in a long name is allowed, but no more, since some names differ by a word."""
    known, text = known_names(), text.strip(" .,'").lower()
    if text in known:
        return known[text]
    close = get_close_matches(text, known, n=1, cutoff=0.95)
    return known[close[0]] if close else None


def canonical_name(typed):
    names = known_item_names()
    lowered = {n.lower(): n for n in names}
    if typed.lower() in lowered:
        return lowered[typed.lower()]
    match = get_close_matches(typed.title(), names, n=1, cutoff=0.85)
    return match[0] if match else typed.strip()


def save_template(name, band):
    NAME_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    path = NAME_TEMPLATE_DIR / f"{name}.png"
    n = 2
    while path.exists():
        path = NAME_TEMPLATE_DIR / f"{name}{EXTRA_TEMPLATE_SEPARATOR}{n}.png"
        n += 1
    to_template_height(band).save(path)
    return path


def read_name(band):
    """The item's name read with Windows OCR, or None unless it's an item the app knows."""
    from bee_ocr import OcrUnavailable, read_lines

    try:
        text = " ".join(line.text for line in read_lines(band.convert("RGB"), NAME_ZOOM))
    except OcrUnavailable:
        return None
    return match_known(text)


def name_unmatched_cards(shot, rows, name_templates):
    """Reads names the saved pictures didn't match (the game redrew its text) and saves them. True if it learned any."""
    learned = False
    for row in rows:
        if row["name"] is None and row["card"][1] - row["card"][0] >= FULL_NAME_BAND_MIN_HEIGHT:
            band = name_band(shot, row["card"])
            name = read_name(band)
            if name:
                path = save_template(name, band)
                name_templates[path.stem] = to_template_height(band)
                learned = True
    return learned


def learn_amount_digits(shot, card, shown):
    glyphs = quantity_glyphs(shot, card)
    if len(glyphs) != len(shown):
        return False
    DIGIT_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    existing = load_digit_templates()
    tag = f"learned{len(existing)}"
    for i, (comp, char) in enumerate(zip(glyphs, shown)):
        picture = digit_picture(shot, comp)
        others = [diff for other, diff in digit_differences(picture, existing).items() if other != char]
        if others and min(others) < LEARN_MIN_DISTANCE_TO_OTHERS:
            continue
        picture.save(DIGIT_TEMPLATE_DIR / f"{GLYPH_FILE_NAMES.get(char, char)}_{tag}_{i:02d}.png")
    return True


class UnreadAmounts:
    def __init__(self):
        self.cards = {}

    def collect(self, shot, rows):
        for row in rows:
            if row["name"] and row["qty"] is None and row["name"] not in self.cards:
                self.cards[row["name"]] = (shot, row["card"])

    def add(self, name, shot, card):
        self.cards.setdefault(name, (shot, card))

    def forget(self, names):
        for name in names:
            self.cards.pop(name, None)

    def ask_amounts(self):
        if not self.cards:
            return {}
        print("===== Amounts That Couldn't Be Read =====")
        print("Each card is shown in a small window -- type the amount exactly as the card shows it (e.g. x216 or 5/10),")
        print("press Enter to skip one, or Esc to skip the rest. The scanner learns the digits for next time.")
        amounts = {}
        with PreviewWindow() as window:
            for i, (name, (shot, card)) in enumerate(self.cards.items(), 1):
                top, _, bottom = card
                window.show(shot.crop((0, top, REFERENCE_CARD_WIDTH, bottom)), f"{name} ({i} of {len(self.cards)})")
                try:
                    value, shown = self._ask_one(name)
                except Cancelled:
                    break
                if value is not None:
                    amounts[name] = value
                    learned = learn_amount_digits(shot, card, shown)
                    print(f"  {name} = {value:,}" + ("" if learned else " (couldn't learn its digits from this card)"))
        print()
        return amounts

    def _ask_one(self, name):
        while True:
            shown = read_line(f"{name}: ").strip().lower().replace(",", "").replace(" ", "")
            if not shown:
                return None, ""
            value = parse_quantity(shown)
            if value is not None:
                return value, shown
            print("  Type it like the card shows it, e.g. x216 or 5/10.")


class UnknownCards:
    def __init__(self):
        self.cards = []

    def collect(self, shot, rows):
        for row in rows:
            if row["name"] is not None:
                continue
            top, desc_top, bottom = row["card"]
            if desc_top - top < FULL_NAME_BAND_MIN_HEIGHT:
                continue
            band = name_band(shot, row["card"])
            if any(band_difference(band, seen) <= SAME_UNKNOWN_MAX_DIFF for seen, _ in self.cards):
                continue
            self.cards.append((band, shot.crop((0, top, REFERENCE_CARD_WIDTH, bottom))))

    def ask_names(self):
        if not self.cards:
            return []
        print("===== Unrecognised Items =====")
        print(f"The scan found {len(self.cards)} item(s) it doesn't recognise. Each one is shown in a small window --")
        print("type its name to teach the scanner, press Enter to skip it, or press Esc to skip the rest.")
        learned = []
        with PreviewWindow() as window:
            for i, (band, card) in enumerate(self.cards, 1):
                window.show(card, f"Item {i} of {len(self.cards)}")
                try:
                    typed = read_line(f"Item {i} of {len(self.cards)}: ").strip()
                except Cancelled:
                    break
                if not typed:
                    continue
                name = canonical_name(typed)
                save_template(name, band)
                learned.append(name)
                print(f"  learned {name}")
        print()
        return learned
