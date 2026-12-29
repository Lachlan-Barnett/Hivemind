import sys

try:
    import pyautogui
    import pygetwindow
except ImportError:
    sys.exit("Missing dependency: pip install pyautogui")

from PIL import Image

from bss_abort import check_stop, wait
from window_place import remember
from bss_inventory_match import (
    FOUR_NEIGHBOURS, MIN_CARD_SHADE, NAME_BRIGHTER_BY, SHADE_TOLERANCE, _components, find_cards,
)

ROBLOX_TITLE = "Roblox"
PYAUTOGUI_PAUSE_SECONDS = 0.02
pyautogui.PAUSE = PYAUTOGUI_PAUSE_SECONDS
FOCUS_SETTLE_SECONDS = 1.0
SWITCH_SECONDS = 0.5
MENU_SETTLE_SECONDS = 1.0
MOUSEEVENTF_MOVE = 0x0001
NUDGE_PIXELS = 3
NUDGE_SETTLE_SECONDS = 0.01
WHEEL_NOTCH = 120
MOUSEEVENTF_WHEEL = 0x0800

REFERENCE_LIST_WIDTH = 340
STRIP_WIDTH_FRACTION = 0.45
SCALE_CANDIDATES = [round(0.5 + 0.05 * i, 2) for i in range(41)]
SCALE_REFINE_STEP = 0.01
MIN_CARDS_FOR_SCALE = 2
PROBE_COLUMNS = 40
REFERENCE_NAME_PLUS_DESC = 80
NAME_TO_DESC_RATIO = (0.5, 0.85)
MIN_DESC_RUN = 20

GRID_COLUMNS = 4
GRID_PITCH_TO_CELL = (1.04, 1.2)
GRID_MIN_CELL_SHADE = 220
GRID_MIN_CELL_WIDTH = 25
GRID_MIN_ROWS = 3
GRID_LABEL = "grid view"
GRID_LABEL_AREA = (0.25, 0.45)
GRID_LABEL_ZOOM = 2
GRID_BOX_LEFT_OF_LABEL = 1.1
GRID_TICK_MIN_LIGHT = 200
TOP_NOTCHES = 150

EGG_SEARCH_FRACTION = (0.2, 0.3)
EGG_ASPECT = (0.6, 1.05)
EGG_MIN_FILL = 0.6
EGG_MIN_HEIGHT = 15
EGG_MAX_TINT = 45
EGG_BRIGHTNESS_STEPS = (245, 150, 120, 95)
USUAL_ITEMS_BUTTON = (28, 152)
REFERENCE_SCREEN_HEIGHT = 1080
EGG_MIN_Y_FRACTION = 0.09


class ScreenLayout:
    def __init__(self, scale):
        self.scale = scale

    def list_width(self):
        return round(REFERENCE_LIST_WIDTH * self.scale)

    def to_reference(self, strip):
        cropped = strip.crop((0, 0, min(self.list_width(), strip.width), strip.height))
        if abs(self.scale - 1) < 1e-3:
            return cropped
        size = (round(cropped.width / self.scale), round(cropped.height / self.scale))
        return cropped.resize(size, Image.LANCZOS)

    def list_centre(self):
        return self.list_width() // 2, pyautogui.size().height // 2


def nudge_mouse():
    import ctypes

    for dx in (NUDGE_PIXELS, -NUDGE_PIXELS):
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, dx, 0, 0, 0)
        wait(NUDGE_SETTLE_SECONDS)


def hover(point):
    check_stop()
    pyautogui.moveTo(*point)
    nudge_mouse()


def scroll_notches(notches):
    import ctypes

    nudge_mouse()
    check_stop()
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, notches * WHEEL_NOTCH, 0)


def find_roblox_window():
    windows = [w for w in pygetwindow.getWindowsWithTitle(ROBLOX_TITLE) if w.title == ROBLOX_TITLE]
    if not windows:
        sys.exit("Couldn't find the Roblox window -- open Bee Swarm Simulator first.")
    return windows[0]


def switch_to(window):
    """Bring the game to the front as it is, without clicking in it."""
    if window.isMinimized:
        window.restore()
    pyautogui.press("alt")
    try:
        window.activate()
    except pygetwindow.PyGetWindowException:
        pass
    wait(SWITCH_SECONDS)


def focus_roblox():
    print("===== Switching To Roblox =====")
    window = find_roblox_window()
    placement = remember(window._hWnd)
    if window.isMinimized:
        window.restore()
    if not window.isMaximized:
        window.maximize()
    pyautogui.press("alt")
    try:
        window.activate()
    except pygetwindow.PyGetWindowException:
        pass
    wait(FOCUS_SETTLE_SECONDS)
    active = pygetwindow.getActiveWindow()
    if active is None or active.title != ROBLOX_TITLE:
        sys.exit("Found Roblox but couldn't bring it to the front -- click into the game and re-run.")
    width, height = pyautogui.size()
    check_stop()
    hover((width // 2, height // 2))
    pyautogui.click()
    wait(FOCUS_SETTLE_SECONDS)
    print(f"switched (screen {width}x{height})\n")
    return window, placement


def capture_strip():
    check_stop()
    width, height = pyautogui.size()
    return pyautogui.screenshot(region=(0, 0, round(width * STRIP_WIDTH_FRACTION), height)).convert("RGB")


def _cards_at(strip, scale):
    return find_cards(ScreenLayout(scale).to_reference(strip))


def measured_scales(strip):
    gray = strip.convert("L")
    scales = []
    for x in range(0, gray.width, max(gray.width // PROBE_COLUMNS, 1)):
        shades = [gray.getpixel((x, y)) for y in range(gray.height)]
        runs, start = [], 0
        for y in range(1, len(shades) + 1):
            if y == len(shades) or abs(shades[y] - shades[start]) > SHADE_TOLERANCE:
                runs.append((y - start, shades[start]))
                start = y
        for (a_len, a_shade), (b_len, b_shade) in zip(runs, runs[1:]):
            if (min(a_shade, b_shade) >= MIN_CARD_SHADE and a_shade - b_shade in NAME_BRIGHTER_BY
                    and b_len >= MIN_DESC_RUN and NAME_TO_DESC_RATIO[0] <= a_len / b_len <= NAME_TO_DESC_RATIO[1]):
                scales.append(round((a_len + b_len) / REFERENCE_NAME_PLUS_DESC, 2))
    return scales


def detect_layout(strip):
    scales = measured_scales(strip)
    common = sorted(set(scales), key=scales.count, reverse=True)[:3]
    guesses = [1.0] + common + SCALE_CANDIDATES
    best_count, best_scale = 0, None
    for guess in guesses:
        for s in (round(guess + SCALE_REFINE_STEP * i, 3) for i in range(-4, 5)):
            if s <= 0:
                continue
            count = len(_cards_at(strip, s))
            if count > best_count or (count == best_count and best_scale and abs(s - guess) < abs(best_scale - guess)):
                best_count, best_scale = count, s
        if best_count >= MIN_CARDS_FOR_SCALE:
            return ScreenLayout(best_scale)
    return None


def _egg_shapes(screen, box, min_brightness):
    def light_and_grey(p):
        return min(p) >= min_brightness and max(p) - min(p) <= EGG_MAX_TINT

    shapes = []
    for comp in _components(screen, box, light_and_grey, FOUR_NEIGHBOURS):
        x0, y0, x1, y1 = comp["box"]
        bw, bh = x1 - x0, y1 - y0
        if bh < EGG_MIN_HEIGHT or not EGG_ASPECT[0] <= bw / bh <= EGG_ASPECT[1]:
            continue
        if len(comp["pts"]) / (bw * bh) < EGG_MIN_FILL:
            continue
        shapes.append(((x0 + x1) // 2, (y0 + y1) // 2))
    return shapes


def find_items_button(screen):
    w, h = screen.size
    box = (0, 0, round(w * EGG_SEARCH_FRACTION[0]), round(h * EGG_SEARCH_FRACTION[1]))
    shapes = [s for min_brightness in EGG_BRIGHTNESS_STEPS for s in _egg_shapes(screen, box, min_brightness)
              if s[1] >= h * EGG_MIN_Y_FRACTION]
    return min(shapes) if shapes else None


def usual_items_button_spot():
    height_scale = pyautogui.size()[1] / REFERENCE_SCREEN_HEIGHT
    return round(USUAL_ITEMS_BUTTON[0] * height_scale), round(USUAL_ITEMS_BUTTON[1] * height_scale)


def grid_rows(strip):
    """The pixel rows that cross four equal light cells, as (y, [(x0, x1), ...])."""
    gray = strip.convert("L")
    rows = []
    for y in range(gray.height):
        line = gray.crop((0, y, gray.width, y + 1)).tobytes()
        runs, start = [], None
        for x, shade in enumerate(line + b"\0"):
            if shade >= GRID_MIN_CELL_SHADE:
                start = x if start is None else start
            elif start is not None:
                if x - start >= GRID_MIN_CELL_WIDTH:
                    runs.append((start, x))
                start = None
        cells = runs[:GRID_COLUMNS]
        if len(cells) < GRID_COLUMNS:
            continue
        width = cells[0][1] - cells[0][0]
        pitches = [b[0] - a[0] for a, b in zip(cells, cells[1:])]
        if (all(abs(b - a - width) <= 2 for a, b in cells) and max(pitches) - min(pitches) <= 2
                and GRID_PITCH_TO_CELL[0] <= pitches[0] / width <= GRID_PITCH_TO_CELL[1]):
            rows.append((y, cells))
    return rows


def grid_centre(strip):
    """The middle of the item grid, or None if it isn't showing."""
    rows = grid_rows(strip)
    if len(rows) < GRID_MIN_ROWS:
        return None
    cells = rows[0][1]
    return (cells[0][0] + cells[-1][1]) // 2, pyautogui.size().height // 2


def find_grid_box(strip):
    """The Grid View tick box as (x, y, ticked). It's only on screen while the Items menu is scrolled to the top."""
    from bee_ocr import read_lines

    area = strip.crop((0, 0, round(strip.width / STRIP_WIDTH_FRACTION * GRID_LABEL_AREA[0]),
                       round(strip.height * GRID_LABEL_AREA[1])))
    for line in read_lines(area, GRID_LABEL_ZOOM):
        if GRID_LABEL not in line.text.lower():
            continue
        words = [w for w in line.words if w[0].lower() in GRID_LABEL.split()]
        height = max(w[4] for w in words) - min(w[2] for w in words)
        x = round(min(w[1] for w in words) - GRID_BOX_LEFT_OF_LABEL * height)
        y = round((min(w[2] for w in words) + max(w[4] for w in words)) / 2)
        reach = max(round(height / 3), 2)
        box = strip.crop((x - reach, y - reach, x + reach + 1, y + reach + 1)).convert("L")
        return x, y, max(box.tobytes()) >= GRID_TICK_MIN_LIGHT
    return None


def set_grid_view(on):
    """Ticks or unticks Grid View. The mouse must already be over the Items menu."""
    scroll_notches(TOP_NOTCHES)
    wait(NUDGE_SETTLE_SECONDS + MENU_SETTLE_SECONDS / 2)
    box = find_grid_box(capture_strip())
    if box is None:
        return False
    x, y, ticked = box
    if ticked != on:
        hover((x, y))
        pyautogui.click()
        wait(MENU_SETTLE_SECONDS / 2)
    return True


def layout_in_list_view():
    """The list's layout and whether Grid View had to be turned off to see it. (None, False) if the menu isn't open."""
    strip = capture_strip()
    layout = detect_layout(strip)
    if layout:
        return layout, False
    centre = grid_centre(strip)
    if centre is None:
        return None, False
    hover(centre)
    if not set_grid_view(False):
        sys.exit("Couldn't find the Grid View box -- untick it in the Items menu and re-run.")
    layout = detect_layout(capture_strip())
    if layout is None:
        sys.exit("Couldn't switch the Items menu to list view -- untick Grid View and re-run.")
    print("switched Grid View off for the scan")
    return layout, True


def ensure_items_menu_open():
    layout, was_grid = layout_in_list_view()
    if layout:
        print("===== Detected Open Inventory =====")
    else:
        print("===== Opening Inventory =====")
        check_stop()
        found = find_items_button(pyautogui.screenshot().convert("RGB"))
        spots = [found] if found else []
        if usual_items_button_spot() not in spots:
            spots.append(usual_items_button_spot())
        for spot in spots:
            check_stop()
            hover(spot)
            pyautogui.click()
            wait(MENU_SETTLE_SECONDS)
            layout, was_grid = layout_in_list_view()
            if layout:
                break
        if layout is None:
            sys.exit("Couldn't open the Items menu -- open it by hand and re-run.")
    print(f"inventory open (UI scale {layout.scale:g})\n")
    check_stop()
    hover(layout.list_centre())
    return layout, was_grid
