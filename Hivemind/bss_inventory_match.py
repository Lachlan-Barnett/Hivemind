import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from app_paths import APP_DIR
from bee_ocr import complete_number


TEMPLATE_DIR = APP_DIR / "templates"
NAME_TEMPLATE_DIR = TEMPLATE_DIR / "names"
DIGIT_TEMPLATE_DIR = TEMPLATE_DIR / "digits"

BAND_PROBE_XS = (300, 302, 304, 306)
MIN_CARD_SHADE = 200
NAME_BRIGHTER_BY = range(3, 17)
SHADE_TOLERANCE = 3
NAME_BAND_HEIGHTS = range(12, 37)
DESC_BAND_HEIGHTS = range(40, 57)
MAX_TEXT_CUT = 8
HIDDEN_CARD_GAP = 60

NAME_X0, NAME_X1 = 100, 300
REFERENCE_CARD_WIDTH = 310
NAME_TEMPLATE_HEIGHT = 32
FULL_NAME_BAND_MIN_HEIGHT = 28
NAME_MATCH_MAX_DIFF = 6.0
NAME_MIN_MARGIN = 2.0
EXTRA_TEMPLATE_SEPARATOR = "__"

QTY_X0, QTY_X1 = 0, 96
DIGIT_MIN_LIGHT = 155
DIGIT_MAX_TINT = 40
DIGIT_HEIGHTS = range(6, 34)
DIGIT_MAX_WIDTH = 18
DIGIT_MAX_RIGHT_MARGIN = 16
DIGIT_PICTURE_SIZE = (10, 14)
DIGIT_ASPECT_WEIGHT = 80
DIGIT_MATCH_MAX_DIFF = 45
DIGIT_MIN_MARGIN = 5
GLYPH_SIZE_SLACK = 1
GLYPH_MAX_ASPECT_DIFF = 0.15
GLYPH_MATCH_MAX_DIFF = 0.25
GLYPH_MIN_MARGIN = 0.1

DISPLAY_ALIASES = {"Coconuts": "Coconut", "Magic Beans": "Magic Bean"}
GLYPH_FILE_CHARS = {"slash": "/"}


def _rejoin_runs(runs):
    """Joins a band back together where text reaching the card's edge cut across it."""
    joined = []
    for start, end, shade in runs:
        same = next((i for i, (_, b_end, b_shade) in enumerate(joined) if start - b_end <= MAX_TEXT_CUT
                     and b_shade >= MIN_CARD_SHADE and abs(shade - b_shade) <= SHADE_TOLERANCE), None)
        if same is None:
            joined.append((start, end, shade))
        else:
            joined[same:] = [(joined[same][0], end, joined[same][2])]
    return joined


def missing_cards(cards):
    """True if there's room for a card between two that were found, so one wasn't recognised."""
    return any(b[0] - a[2] >= HIDDEN_CARD_GAP for a, b in zip(cards, cards[1:]))


def find_cards(im):
    gray = im.convert("L")
    if gray.width <= max(BAND_PROBE_XS):
        return []
    shades = [max(gray.getpixel((x, y)) for x in BAND_PROBE_XS) for y in range(gray.height)]

    runs, start = [], 0
    for y in range(1, len(shades) + 1):
        if y == len(shades) or abs(shades[y] - shades[start]) > SHADE_TOLERANCE:
            runs.append((start, y, shades[start]))
            start = y
    runs = _rejoin_runs(runs)

    cards = []
    for (a0, a1, a_shade), (b0, b1, b_shade) in zip(runs, runs[1:]):
        if (min(a_shade, b_shade) >= MIN_CARD_SHADE and a1 - a0 in NAME_BAND_HEIGHTS and b1 - b0 in DESC_BAND_HEIGHTS
                and a_shade - b_shade in NAME_BRIGHTER_BY):
            cards.append((a0, b0, b1))
    return cards


def name_band(im, card):
    top, desc_top, _ = card
    return im.crop((NAME_X0, top, NAME_X1, desc_top)).convert("L")


def _mean_abs_diff(a, b):
    if a.size != b.size:
        return float("inf")
    return sum(abs(p - q) for p, q in zip(a.tobytes(), b.tobytes())) / (a.width * a.height)


def load_name_templates():
    return {p.stem: Image.open(p).convert("L") for p in NAME_TEMPLATE_DIR.glob("*.png")}


def template_item_name(stem):
    return stem.split(EXTRA_TEMPLATE_SEPARATOR)[0]


def bottom_rows(im, height):
    return im.crop((0, im.height - height, im.width, im.height))


def to_template_height(band):
    if band.height >= NAME_TEMPLATE_HEIGHT:
        return bottom_rows(band, NAME_TEMPLATE_HEIGHT)
    padded = Image.new("L", (band.width, NAME_TEMPLATE_HEIGHT), band.getpixel((0, 0)))
    padded.paste(band, (0, NAME_TEMPLATE_HEIGHT - band.height))
    return padded


def band_difference(a, b):
    rows = min(a.height, b.height)
    return _mean_abs_diff(bottom_rows(a, rows), bottom_rows(b, rows))


def match_name(band, templates):
    best_per_item = {}
    for stem, tmpl in templates.items():
        item = template_item_name(stem)
        best_per_item[item] = min(best_per_item.get(item, float("inf")), band_difference(band, tmpl))
    scores = sorted((diff, item) for item, diff in best_per_item.items())
    if not scores or scores[0][0] > NAME_MATCH_MAX_DIFF:
        return None
    if len(scores) > 1 and scores[1][0] - scores[0][0] < NAME_MIN_MARGIN:
        return None
    return DISPLAY_ALIASES.get(scores[0][1], scores[0][1])


def _is_digit_light(px, min_light):
    return min(px) >= min_light and max(px) - min(px) <= DIGIT_MAX_TINT


EIGHT_NEIGHBOURS = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
FOUR_NEIGHBOURS = [(-1, 0), (1, 0), (0, -1), (0, 1)]


DIGIT_RETRIES = [(FOUR_NEIGHBOURS, 155), (FOUR_NEIGHBOURS, 145), (EIGHT_NEIGHBOURS, 145), (EIGHT_NEIGHBOURS, 170), (FOUR_NEIGHBOURS, 170)]


def _components(im, box, is_text, neighbours=EIGHT_NEIGHBOURS):
    x0, y0, x1, y1 = box
    px = im.load()
    seen, comps = set(), []
    for y in range(y0, y1):
        for x in range(x0, x1):
            if (x, y) in seen or not is_text(px[x, y]):
                continue
            stack, pts = [(x, y)], []
            seen.add((x, y))
            while stack:
                cx, cy = stack.pop()
                pts.append((cx, cy))
                for dx, dy in neighbours:
                    nx, ny = cx + dx, cy + dy
                    if x0 <= nx < x1 and y0 <= ny < y1 and (nx, ny) not in seen and is_text(px[nx, ny]):
                        seen.add((nx, ny))
                        stack.append((nx, ny))
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            comps.append({"pts": pts, "box": (min(xs), min(ys), max(xs) + 1, max(ys) + 1)})
    return comps


def _digit_line(last, comps):
    """The digits running left from `last`: same baseline, or a slash that pokes out above and below it."""
    _, top, _, bottom = last["box"]
    height = bottom - top
    line = [last]
    for c in comps:
        x0, y0, x1, y1 = c["box"]
        if x1 > line[-1]["box"][0] + 1:
            continue
        slash = y0 <= top and y1 > bottom + 0.15 * height and y1 - y0 <= 2 * height
        level = abs(y1 - bottom) <= max(1, 0.1 * height) and 0.6 * height <= y1 - y0 <= 1.15 * height + 1
        if not slash and not level:
            continue
        if line[-1]["box"][0] - x1 > max(4, 0.35 * height):
            break
        line.append(c)
    return line


def quantity_glyphs(im, card, neighbours=None, min_light=None):
    _, desc_top, bottom = card
    right = min(QTY_X1, im.width)
    comps = [c for c in _components(im, (QTY_X0, desc_top, right, min(bottom, im.height)), lambda px: _is_digit_light(px, min_light or DIGIT_MIN_LIGHT),
                                     neighbours or EIGHT_NEIGHBOURS)
             if c["box"][3] - c["box"][1] in DIGIT_HEIGHTS and c["box"][2] - c["box"][0] <= DIGIT_MAX_WIDTH]
    comps.sort(key=lambda c: c["box"][2], reverse=True)
    # An amount always ends at the card's right edge, so a line ending short of it has lost its last digits.
    lines = [_digit_line(c, comps) for c in comps if right - c["box"][2] <= DIGIT_MAX_RIGHT_MARGIN]
    return list(reversed(max(lines, key=len))) if lines else []


def digit_picture(im, comp):
    x0, y0, x1, y1 = comp["box"]
    gray, picture = im.crop(comp["box"]).convert("L"), Image.new("L", (x1 - x0, y1 - y0), 0)
    for x, y in comp["pts"]:
        picture.putpixel((x - x0, y - y0), gray.getpixel((x - x0, y - y0)))
    return picture


def _digit_features(picture):
    return picture.resize(DIGIT_PICTURE_SIZE, Image.BILINEAR).tobytes(), picture.width / picture.height


def load_digit_templates():
    templates = []
    for p in DIGIT_TEMPLATE_DIR.glob("*.png"):
        label = p.stem.split("_")[0]
        templates.append((GLYPH_FILE_CHARS.get(label, label), *_digit_features(Image.open(p).convert("L"))))
    return templates


def digit_differences(picture, templates):
    pixels, aspect = _digit_features(picture)
    best = {}
    for char, t_pixels, t_aspect in templates:
        diff = sum(abs(a - b) for a, b in zip(pixels, t_pixels)) / len(pixels) + DIGIT_ASPECT_WEIGHT * abs(aspect - t_aspect)
        best[char] = min(best.get(char, float("inf")), diff)
    return best


def classify_digit(picture, templates):
    ranked = sorted((diff, char) for char, diff in digit_differences(picture, templates).items())
    if not ranked or ranked[0][0] > DIGIT_MATCH_MAX_DIFF:
        return None
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < DIGIT_MIN_MARGIN:
        return None
    return ranked[0][1]


def glyph_mask(comp):
    x0, y0, x1, y1 = comp["box"]
    return frozenset((x - x0, y - y0) for x, y in comp["pts"]), (x1 - x0, y1 - y0)


def load_glyph_templates(folder):
    templates = []
    for p in folder.glob("*.png"):
        label = p.stem.split("_")[0]
        im = Image.open(p).convert("L")
        pts = frozenset((x, y) for y in range(im.height) for x in range(im.width) if im.getpixel((x, y)) > 127)
        templates.append((GLYPH_FILE_CHARS.get(label, label), pts, im.size))
    return templates


def _rescale_mask(mask, size, new_size):
    im = Image.new("L", size, 0)
    for x, y in mask:
        im.putpixel((x, y), 255)
    im = im.resize(new_size, Image.BILINEAR)
    return frozenset((x, y) for y in range(im.height) for x in range(im.width) if im.getpixel((x, y)) >= 128)


def _mask_mismatch(a, a_size, b, b_size):
    if abs(a_size[0] - b_size[0]) > GLYPH_SIZE_SLACK or abs(a_size[1] - b_size[1]) > GLYPH_SIZE_SLACK:
        if abs(a_size[0] / a_size[1] - b_size[0] / b_size[1]) > GLYPH_MAX_ASPECT_DIFF:
            return float("inf")
        a, a_size = _rescale_mask(a, a_size, b_size), b_size
    best = float("inf")
    for dx in range(-GLYPH_SIZE_SLACK, GLYPH_SIZE_SLACK + 1):
        for dy in range(-GLYPH_SIZE_SLACK, GLYPH_SIZE_SLACK + 1):
            shifted = {(x + dx, y + dy) for x, y in b}
            best = min(best, len(a ^ shifted) / max(len(a), len(b)))
    return best


def classify_glyph(comp, templates, max_diff=GLYPH_MATCH_MAX_DIFF):
    mask, size = glyph_mask(comp)
    per_char = {}
    for char, t_mask, t_size in templates:
        per_char[char] = min(per_char.get(char, float("inf")), _mask_mismatch(mask, size, t_mask, t_size))
    ranked = sorted(per_char.items(), key=lambda kv: kv[1])
    if not ranked or ranked[0][1] > max_diff:
        return None
    if len(ranked) > 1 and ranked[1][1] - ranked[0][1] < GLYPH_MIN_MARGIN:
        return None
    return ranked[0][0]


def parse_quantity(raw):
    if "?" in raw or not raw:
        return None
    if raw.startswith("x") and raw[1:].isdigit():
        return int(raw[1:])
    parts = raw.split("/")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0])
    return None


def read_quantity(im, card, digit_templates):
    def read(neighbours, min_light):
        return "".join(classify_digit(digit_picture(im, c), digit_templates) or "?"
                       for c in quantity_glyphs(im, card, neighbours, min_light))

    raw = read(EIGHT_NEIGHBOURS, DIGIT_MIN_LIGHT)
    if parse_quantity(raw) is None:
        # A digit touching a light icon runs into it, so cut the digits out more strictly and keep the fullest reading.
        retries = [read(n, light) for n, light in DIGIT_RETRIES]
        raw = max((r for r in retries if parse_quantity(r) is not None), key=len, default=raw)
    if "?" in raw:
        boxes = [c["box"] for c in quantity_glyphs(im, card)]
        raw = complete_number(raw, im.crop((min(b[0] for b in boxes) - 4, min(b[1] for b in boxes) - 4,
                                            max(b[2] for b in boxes) + 4, max(b[3] for b in boxes) + 4))) or raw
    return raw, parse_quantity(raw)


def process_image(im, name_templates=None, digit_templates=None):
    name_templates = name_templates if name_templates is not None else load_name_templates()
    digit_templates = digit_templates if digit_templates is not None else load_digit_templates()
    rows = []
    for card in find_cards(im):
        name = match_name(name_band(im, card), name_templates)
        qty_raw, qty = read_quantity(im, card, digit_templates) if name else ("", None)
        rows.append({"card": card, "name": name, "qty_raw": qty_raw, "qty": qty})
    return rows


def _debug_font():
    try:
        return ImageFont.truetype("arial.ttf", 14)
    except OSError:
        return ImageFont.load_default()


def build_debug_image(im, rows):
    annotated = im.convert("RGB")
    draw = ImageDraw.Draw(annotated)
    font = _debug_font()
    for row in rows:
        top, desc_top, bottom = row["card"]
        draw.rectangle([NAME_X0, top, NAME_X1, desc_top - 1], outline="red", width=2)
        for c in quantity_glyphs(im, row["card"]) if row["name"] else []:
            draw.rectangle(list(c["box"]), outline="lime", width=1)
        label = f"{row['name'] or '(not tracked)'} | {row['qty_raw']!r} -> {row['qty']}"
        draw.rectangle([NAME_X0, desc_top + 2, NAME_X0 + 200, desc_top + 18], fill="black")
        draw.text((NAME_X0 + 2, desc_top + 2), label, fill="yellow", font=font)
    return annotated


def record_positions(positions, rows, screen_index):
    for card_index, row in enumerate(rows):
        if row["name"]:
            key = (-screen_index, card_index)
            positions[row["name"]] = min(positions.get(row["name"], key), key)
