from pathlib import Path

from PIL import Image, ImageOps

from bss_inventory_match import FOUR_NEIGHBOURS, _components, classify_glyph, glyph_mask, load_glyph_templates
from app_paths import APP_DIR
from bee_ocr import complete_number

HERE = APP_DIR
HONEY_SHOT_PATH = HERE / "screenshots" / "inventory" / "honey.png"
HONEY_GLYPH_DIR = HERE / "templates" / "glyphs_honey"
HONEY_REGION_FRACTION = 0.19
SEARCH_X_FRACTION = (0.32, 0.75)   # starts right of the buff icons, whose yellow tiles look like honey digits
COLUMN_GAP = 6
UPSCALE = 4
REFERENCE_BOX_HEIGHT = 15
DIGIT_HEIGHT_FRACTION = 0.6
HONEY_TEXT_COLOUR = (255, 226, 128)
HONEY_TEXT_TOLERANCE = (12, 14, 25)
LINE_HALF_HEIGHT = 12
HONEY_OCR_BAR_SHADE = 90
OCR_MARGIN = 20


def is_honey_yellow(p):
    return p[0] > 200 and p[1] > 170 and p[2] < 180 and p[0] - p[2] > 60


def is_honey_text_colour(p):
    return all(abs(c - t) <= tol for c, t, tol in zip(p, HONEY_TEXT_COLOUR, HONEY_TEXT_TOLERANCE))


def locate_honey_number(im, search_box=None):
    x0, y0, x1, y1 = search_box or (int(im.width * SEARCH_X_FRACTION[0]), 0,
                                    int(im.width * SEARCH_X_FRACTION[1]), im.height)
    px = im.load()
    hits = [(x, y) for x in range(x0, x1) for y in range(y0, y1) if is_honey_text_colour(px[x, y])]
    if not hits:
        return None
    row_counts = {}
    for _, y in hits:
        row_counts[y] = row_counts.get(y, 0) + 1
    centre = max(row_counts, key=row_counts.get)
    band = [(x, y) for x, y in hits if abs(y - centre) <= LINE_HALF_HEIGHT]
    cols = sorted({x for x, _ in band})
    end = cols[0]
    for x in cols[1:]:
        if x - end > COLUMN_GAP:
            break
        end = x
    rows = [y for x, y in band if cols[0] <= x <= end]
    return cols[0] - 2, min(rows) - 2, end + 3, max(rows) + 4


def honey_glyphs(im, box, normalise):
    region = im.crop(box)
    factor = UPSCALE * (REFERENCE_BOX_HEIGHT / region.height if normalise else 1)
    big = region.resize((round(region.width * factor), round(region.height * factor)), Image.BICUBIC)
    comps = [c for c in _components(big, (0, 0, big.width, big.height), is_honey_yellow, FOUR_NEIGHBOURS)
             if c["box"][3] - c["box"][1] >= UPSCALE]
    if not comps:
        return [], 0
    tallest = max(c["box"][3] - c["box"][1] for c in comps)
    digits = sorted((c for c in comps if c["box"][3] - c["box"][1] >= DIGIT_HEIGHT_FRACTION * tallest),
                    key=lambda c: c["box"][0])
    # The game can draw one comma as two pieces, so count the gaps with something in them rather than the pieces.
    commas = sum(any(a["box"][2] <= (c["box"][0] + c["box"][2]) / 2 <= b["box"][0] for c in comps)
                 for a, b in zip(digits, digits[1:]))
    return digits, commas


def dark_on_white(picture):
    """The yellow number as dark text on white, which Windows OCR reads far better than the game's own colours."""
    text = picture.getchannel("G").point(lambda v: 255 - min(max(v - HONEY_OCR_BAR_SHADE, 0) * 2, 255))
    return ImageOps.expand(text, OCR_MARGIN, fill=255).convert("RGB")


def _read_digits(digits, commas, templates, picture):
    raw = "".join(classify_glyph(c, templates) or "?" for c in digits)
    raw = complete_number(raw, dark_on_white(picture)) or raw
    if not raw or not raw.isdigit():
        return None, f"read '{raw}'"
    if not 3 * commas + 1 <= len(raw) <= 3 * commas + 3:
        return None, f"read '{raw}' but the {commas} comma(s) don't fit that many digits"
    return int(raw), raw


def read_honey(im, search_box=None, templates=None):
    box = locate_honey_number(im, search_box)
    if box is None:
        return None, "honey number not found"
    templates = templates if templates is not None else load_glyph_templates(HONEY_GLYPH_DIR)
    detail = ""
    for normalise in (False, True):
        value, detail = _read_digits(*honey_glyphs(im, box, normalise), templates, im.crop(box))
        if value is not None:
            return value, detail
    return None, detail


def learn_honey_digits(im, value):
    box = locate_honey_number(im)
    if box is None:
        return False
    digits, _ = honey_glyphs(im, box, normalise=False)
    truth = str(value)
    if len(digits) != len(truth):
        return False
    HONEY_GLYPH_DIR.mkdir(parents=True, exist_ok=True)
    tag = f"learned{len(list(HONEY_GLYPH_DIR.glob('*.png')))}"
    for i, (comp, char) in enumerate(zip(digits, truth)):
        mask, size = glyph_mask(comp)
        img = Image.new("L", size, 0)
        for x, y in mask:
            img.putpixel((x, y), 255)
        img.save(HONEY_GLYPH_DIR / f"{char}_{tag}_{i:02d}.png")
    return True


def take_honey_photo():
    import pyautogui

    from bss_abort import check_stop

    check_stop()
    width, height = pyautogui.size()
    return pyautogui.screenshot(region=(0, 0, width, round(height * HONEY_REGION_FRACTION))).convert("RGB")


def read_honey_photos(shots):
    print("===== Reading Honey =====")
    HONEY_SHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    shots[0].save(HONEY_SHOT_PATH)
    for number, shot in enumerate(shots[1:], 2):
        shot.save(HONEY_SHOT_PATH.with_name(f"{HONEY_SHOT_PATH.stem}_{number}.png"))
    detail = "no photo"
    for shot in shots:
        honey, detail = read_honey(shot)
        if honey is not None:
            print(f"honey: {honey_with_short_form(honey)}\n")
            return honey
    print(f"honey not read ({detail})\n")
    return None


def honey_with_short_form(honey):
    from bss_tables import fmt_honey

    return f"{honey:,} ({fmt_honey(honey)})"
