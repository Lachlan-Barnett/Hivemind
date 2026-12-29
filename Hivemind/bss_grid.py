"""The Grid View round: hovers over every item, photographs its name label, and reads names and amounts afterwards."""
import time

from PIL import Image, ImageChops

from bss_abort import photos_first, wait
from bss_inventory_match import TEMPLATE_DIR, read_quantity
from bss_learn import match_known
from bss_roblox_window import capture_strip, grid_rows, hover, scroll_notches

CELL_SIZE = 69
AMOUNT_TOP = 40
ICON_BOTTOM = 0.55
CELL_MIN_SHADE = 225
CELL_MAX_SPREAD = 8
SAME_ICON_MAX_DIFF = 4
SCROLL_NOTCHES = 6
MAX_SCREENS = 40
SETTLE_SECONDS = 0.15
LABEL_WAIT_SECONDS = 0.6
LABEL_POLL_SECONDS = 0.03
LABEL_MIN_CHANGE = 60
LABEL_REACH = 3
LABEL_MIN_SIZE = (0.2, 0.15)
LABEL_MAX_HEIGHT = 0.6
LABEL_SLACK = 1.6
LABEL_MIN_WHITE = 150
LABEL_MAX_SHADE = 80
LABEL_SAME_SHARE = 0.05
LABEL_ZOOM = 3
COUNT_DRIFT = (5, 0.02)
ICON_DIR = TEMPLATE_DIR / "icons"
WIKI_DIR = TEMPLATE_DIR / "wiki_icons"
WIKI_BOX, WIKI_CENTRE = 54, (34.25, 33.75)   # where the game draws an item in a cell, measured on the Comforting Vial
WIKI_MAX_DIFF = 4.5   # the wiki's Comforting Vial differs by 2.6 from the game's, and the closest other item by 6.8
CELL_COLOUR = (234, 238, 237)
ICON_MAX_DIFF = 0.5   # the same icon differs by about 0.1 between photos, and different ones by 1.1 or more


class GridItem:
    def __init__(self, cell, label):
        self.cell = cell
        self.label = label
        self.name = None
        self.raw, self.qty = "", None


def _clean_edge(gray, x0, x1, y):
    if not 0 <= y < gray.height:
        return False
    low, high = gray.crop((x0, y, x1, y + 1)).getextrema()
    return low >= CELL_MIN_SHADE and high - low <= CELL_MAX_SPREAD


def grid_cells(strip):
    """Every whole cell on screen as rows of (x0, y0, x1, y1), top to bottom."""
    rows = grid_rows(strip)
    if not rows:
        return []
    columns = max((cells for _, cells in rows), key=lambda cells: sum(b - a for a, b in cells))
    size = max(b - a for a, b in columns)
    pitch = (columns[-1][0] - columns[0][0]) / (len(columns) - 1)
    gap = round(pitch) - size
    ys = [y for y, _ in rows]

    def in_gaps(top):   # the gaps between cells never look like a row of cells, so the right offset has none there
        return sum((y - top) % pitch >= size + 0.5 for y in ys)

    def at_edges(top):
        return sum((y - top) % pitch < gap or size - gap <= (y - top) % pitch < size for y in ys)

    scores = {top: (-in_gaps(top), at_edges(top)) for top in range(round(pitch))}
    best = [top for top, score in scores.items() if score == max(scores.values())]
    offset = best[len(best) // 2]
    gray, inset, found = strip.convert("L"), round(size * 0.15), []
    for n in range(int(strip.height / pitch) + 1):
        y0 = round(offset + n * pitch)
        row = [(x0, y0, x0 + size, y0 + size) for x0, _ in columns
               if _clean_edge(gray, x0 + inset, x0 + size - inset, y0 + 2)
               and _clean_edge(gray, x0 + inset, x0 + size - inset, y0 + size - 3)]
        if row:
            found.append(row)
    return found


def _icons(strip, row):
    return [strip.crop((x0, y0, x1, y0 + round((y1 - y0) * ICON_BOTTOM))).convert("L").resize((24, 14), Image.BILINEAR)
            for x0, y0, x1, y1 in row]


def _same_row(a, b):
    """Compares whole rows, since single icons can look alike (the two gingerbread bears)."""
    return len(a) == len(b) and all(
        sum(abs(p - q) for p, q in zip(x.tobytes(), y.tobytes())) / (x.width * x.height) <= SAME_ICON_MAX_DIFF
        for x, y in zip(a, b))


def find_label(before, now, cell, row):
    """The name label that appeared over this cell, or None.

    The game shows through between the cells and past the menu, and moves, so only changes on the cells count.
    """
    x0, y0, x1, y1 = cell
    size, edge = x1 - x0, row[-1][2]
    end = min(x1 + round(size * LABEL_REACH), now.width)
    changed = ImageChops.difference(before.crop((x0, y0, end, y1)).convert("L"), now.crop((x0, y0, end, y1)).convert("L"))
    changed = changed.point(lambda d: 255 if d >= LABEL_MIN_CHANGE else 0)
    inner = Image.new("L", (size, size))   # without the cell's outermost pixels, where the game can still show through
    inner.paste(changed.crop((2, 2, size - 2, size - 2)), (2, 2))
    own = inner.getbbox()
    if own is None or not LABEL_MIN_SIZE[1] <= (own[3] - own[1]) / size <= LABEL_MAX_HEIGHT:
        return None
    boxes = [(a - x0, changed.crop((a - x0, own[1], b - x0, own[3])).getbbox()) for a, _, b, _ in row if x0 <= a < end]
    right = max(offset + box[2] for offset, box in boxes if box)
    if right - own[0] < LABEL_MIN_SIZE[0] * size:
        return None
    top, bottom = y0 + own[1], y0 + own[3]
    right += x0
    if right >= edge - 4:   # it runs past the grid, so follow the dark strip above its letters
        strip = now.crop((edge - 4, top + 1, end, top + 3)).convert("L").point(lambda v: 255 if v > LABEL_MAX_SHADE else 0)
        light = strip.getbbox()
        right = edge - 4 + light[0] if light else end
    return now.crop((x0 + own[0], top, right, bottom))


def _same_text(a, b):
    """The label is see-through, so only its white letters are compared, as far as both photos go."""
    width, letters = min(a.width, b.width), []
    for label in (a, b):
        white = label.crop((0, 0, width, label.height)).convert("L").point(lambda v: 255 if v >= LABEL_MIN_WHITE else 0)
        letters.append(white.crop(white.getbbox()) if white.getbbox() else white)
    a, b = letters
    size = min(a.width, b.width), min(a.height, b.height)
    if abs(a.width - b.width) > 2 or abs(a.height - b.height) > 2:
        return False
    different = sum(p != q for p, q in zip(a.crop((0, 0, *size)).tobytes(), b.crop((0, 0, *size)).tobytes()))
    return different <= LABEL_SAME_SHARE * size[0] * size[1]


def photograph_label(before, cell, row, previous):
    """Hovers over the cell and waits for its own label: the last item's label can stay up for a moment."""
    hover(((cell[0] + cell[2]) // 2, (cell[1] + cell[3]) // 2))
    end, last = time.monotonic() + LABEL_WAIT_SECONDS, None
    while time.monotonic() < end:
        wait(LABEL_POLL_SECONDS)
        label = find_label(before, capture_strip(), cell, row)
        if label and last and _same_text(label, last) and not (previous and _same_text(label, previous)):
            return label
        last = label
    return None


def rows_joined(done, rows):
    """How many of the rows at the top of this screen are the last ones already done, matched in order."""
    return next((n for n in range(min(len(done), len(rows)), 0, -1)
                 if all(_same_row(a, b) for a, b in zip(done[-n:], rows))), 0)


def photograph_grid(folder):
    """Goes down the grid from the top. Returns (items, whole), where whole is False if a scroll may have skipped a row."""
    items, done, whole, previous, number, settle = [], [], True, None, 0, SETTLE_SECONDS
    cells = grid_cells(capture_strip())
    if not cells:
        return items, False
    left, right = cells[0][0][0], max(row[-1][2] for row in cells)
    middle = cells[len(cells) // 2][0][1]
    beside = (right + max((right - left) // 30, 4), middle)

    def look(notches=0):
        """Scrolls with the mouse over the grid, then parks it beside, so no label is in the photo."""
        if notches:
            hover(((left + right) // 2, middle))
            scroll_notches(notches)
        hover(beside)
        wait(settle)
        strip = capture_strip()
        rows = [(row, _icons(strip, row)) for row in grid_cells(strip)]
        return strip, rows, rows_joined(done, [icons for _, icons in rows])

    strip, rows, joined = look()
    for _ in range(MAX_SCREENS):
        fresh = rows[joined:]
        if not fresh:
            return items, whole
        number += 1
        strip.save(folder / f"grid_{number:02d}.png")
        for row, icons in fresh:
            for cell in row:
                started = time.monotonic()
                label = photograph_label(strip, cell, row, previous)
                if label is not None:
                    settle = max(settle, (time.monotonic() - started) * LABEL_SLACK)
                    previous = label
                items.append(GridItem(strip.crop(cell), label))
                if label is not None:
                    label.save(folder / f"hover_{len(items):03d}.png")
            done.append(icons)
        strip, rows, joined = look(-SCROLL_NOTCHES)
        for _ in range(SCROLL_NOTCHES - 1):
            if joined:
                break
            strip, rows, joined = look(1)
        whole = whole and joined > 0
    return items, False


def read_label(label):
    from bee_ocr import read_lines

    for zoom in (LABEL_ZOOM, LABEL_ZOOM + 1):
        for line in read_lines(label.convert("RGB"), zoom):
            name = match_known(line.text)
            if name:
                return name
    return None


def icon_of(cell):
    """The part of a full-size cell above its amount."""
    return cell.crop((0, 0, CELL_SIZE, round(CELL_SIZE * ICON_BOTTOM))).convert("RGB")


def _icon_pixels(icon):
    return icon.resize((24, 14), Image.BILINEAR).tobytes()


def load_icons():
    icons = {}
    for path in ICON_DIR.glob("*.png"):
        with Image.open(path) as icon:
            icons[path.stem] = _icon_pixels(icon.convert("RGB"))
    return icons


def wiki_icon(picture):
    """A wiki picture drawn the way the game draws it in a cell."""
    picture = picture.convert("RGBA")
    picture = picture.crop(picture.getchannel("A").getbbox())
    zoom = 4   # drawn big and shrunk, so it can sit between two pixels
    scale = WIKI_BOX * zoom / max(picture.size)
    picture = picture.resize((round(picture.width * scale), round(picture.height * scale)), Image.LANCZOS)
    cell = Image.new("RGB", (CELL_SIZE * zoom, CELL_SIZE * zoom), CELL_COLOUR)
    x, y = (round(middle * zoom - side / 2) for middle, side in zip(WIKI_CENTRE, picture.size))
    cell.paste(picture, (x, y), picture)
    return icon_of(cell.resize((CELL_SIZE, CELL_SIZE), Image.BOX))


def load_wiki_icons():
    icons = {}
    for path in WIKI_DIR.glob("*.webp"):
        with Image.open(path) as picture:
            icons[path.stem] = _icon_pixels(wiki_icon(picture))
    return icons


def match_icon(icon, icons, max_diff=ICON_MAX_DIFF):
    """The item with this picture, or None if there isn't one or several share it (the two gingerbread bears)."""
    pixels = _icon_pixels(icon)
    close = [name for name, saved in icons.items()
             if sum(abs(a - b) for a, b in zip(pixels, saved)) / len(pixels) <= max_diff]
    return close[0] if len(close) == 1 else None


def read_grid(items, digit_templates):
    """Reads each photo. Returns {name: item}. Items are named by their label, or else by their saved picture.

    One that neither can name, or that came up on two amounts, is left out."""
    found, twice, icons, wiki_icons = {}, set(), load_icons(), load_wiki_icons()
    for item in items:
        photos_first()
        item.name = read_label(item.label) if item.label is not None else None
        if item.cell.width != CELL_SIZE:
            item.cell = item.cell.resize((CELL_SIZE, CELL_SIZE), Image.LANCZOS)
    labelled = {item.name for item in items}
    for item in items:
        if item.name is None:
            icon = icon_of(item.cell)
            name = match_icon(icon, icons) or match_icon(icon, wiki_icons, WIKI_MAX_DIFF)
            item.name = name if name not in labelled else None
        cell = item.cell
        item.raw, item.qty = read_quantity(cell, (0, AMOUNT_TOP, CELL_SIZE), digit_templates)
        if item.name in found and found[item.name].qty != item.qty:
            twice.add(item.name)
        elif item.name:
            found[item.name] = item
    for name in twice:
        del found[name]
    for name in (found.keys() & labelled) - icons.keys():   # only a name read off its label is sure enough to learn from
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        icon_of(found[name].cell).save(ICON_DIR / f"{name}.png")
    return found


def amounts_agree(a, b):
    """Amounts tick up while the scan runs, so a small difference is the game moving on, not a misread."""
    return abs(a - b) <= max(COUNT_DRIFT[0], COUNT_DRIFT[1] * max(a, b))
