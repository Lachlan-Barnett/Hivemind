"""Reads the amulets you're wearing. They're round icons in the block of gear right of the hotbar, and hovering one shows
its stats in a dark box, so every spot in the block is hovered and photographed, then the photos are read."""
import pyautogui
from PIL import Image, ImageOps

import amulets
import read_debug
from bee_ocr import read_lines
from bss_abort import arm, release, taking_photos, wait
from bss_roblox_window import hover, switch_to
from buff_hover import CURSOR_SLACK, MouseLocked

REFERENCE_SCREEN_HEIGHT = 1080
# The block on a 1080-high screen: four across, right of the screen's middle, filling upwards from the bottom.
# One row more than has been seen, for players with more gear
RIGHT_OF_CENTRE = (277, 308, 339, 370)
UP_FROM_BOTTOM = (16, 47, 78, 110, 141)
SETTLE_SECONDS = 0.15
# The box can open on any side of the cursor
REACH = 460
FIND_ZOOM = 2
# The % signs are so thin they read as "0." unless the box is made pure black and white
READ_ZOOMS = (4, 3)
TEXT_LIGHT = (80, 120)
BOX_DARK_MAX = 60
BOX_EDGE = 3


def scan_amulets(window, on_photos):
    """(offered, worn): the old and new amulets of a Keep / Replace screen if one is open, or else the ones you're
    wearing."""
    start = pyautogui.position()
    with taking_photos():
        arm()
        try:
            switch_to(window)
            screen = pyautogui.screenshot().convert("RGB")
            offered = offered_in(screen)
            photos = [] if offered else hover_gear()
        finally:
            pyautogui.moveTo(*start)
            release()
    if not offered:   # Scan everything mustn't cover a Keep / Replace screen before it's answered
        on_photos()
    out = read_debug.folder("amulets")
    read_debug.save(out / amulets.LAST_READ_NAME, screen)
    worn = {}
    for number, photo in enumerate(photos, 1):
        amulet = read_worn(photo)
        if amulet:
            worn[amulets.family(amulet.kind)] = amulet
            read_debug.save(out / f"worn_{number:02d}.png", photo)
    return offered, list(worn.values())


def offered_in(screen):
    found = amulets.read_amulets(screen)
    return found if len(found) == 2 and any(amulet.kind for amulet in found) else []


def hover_gear():
    width, height = pyautogui.size()
    scale = height / REFERENCE_SCREEN_HEIGHT
    photos = []
    for up in UP_FROM_BOTTOM:
        for right in RIGHT_OF_CENTRE:
            spot = round(width / 2 + right * scale), round(height - up * scale)
            hover(spot)
            wait(SETTLE_SECONDS)
            x, y = pyautogui.position()
            if abs(x - spot[0]) > CURSOR_SLACK or abs(y - spot[1]) > CURSOR_SLACK:
                raise MouseLocked("The game is holding the mouse in the middle of the screen, so it can't hover your "
                                  "amulets. Turn off Shift Lock (or zoom out of first person), then press Scan Amulets "
                                  "again.")
            reach = round(REACH * scale)
            left, top = max(0, x - reach), max(0, y - reach)
            photos.append(pyautogui.screenshot(region=(left, top, min(width, x + reach) - left,
                                                       min(height, y + reach) - top)).convert("RGB"))
    return photos


def read_worn(photo):
    """The amulet whose box is showing, or None. The box is found from the amulet's name, its first line, and read
    again on its own so the game around it can't get mixed in."""
    name = next((line for line in read_lines(photo, FIND_ZOOM) if amulets.amulet_kind(line.text)), None)
    if name is None:
        return None
    box = photo.crop(box_around(photo, name.box)).convert("L")
    dark, light = TEXT_LIGHT
    for zoom in READ_ZOOMS:
        big = box.resize((box.width * zoom, box.height * zoom), Image.BICUBIC)
        text = ImageOps.invert(big.point(lambda v: max(0, min(255, (v - dark) * 255 // (light - dark))))).convert("RGB")
        amulet = amulets.build_amulet(line.text for line in sorted(read_lines(text), key=lambda line: line.box[1]))
        if not any(lost_percent(stat) for stat in amulet.stats):
            break
    return amulet if amulet.kind and (amulet.stats or amulet.passives) else None


def lost_percent(stat):
    return stat.text.startswith("+") and "%" not in stat.text and amulets.STATS.get(stat.name, {}).get("typical", 1) < 1


def box_around(photo, name):
    def dark(x, y):
        return max(photo.getpixel((x, y))) <= BOX_DARK_MAX

    left, right, top = round(name[0]), round(name[2]), max(0, round(name[1]) - BOX_EDGE)
    while left > 0 and dark(left - 1, top):
        left -= 1
    while right < photo.width and dark(right, top):
        right += 1
    bottom = round(name[3])
    edge = min(left + BOX_EDGE, photo.width - 1)
    while bottom < photo.height and dark(edge, bottom):
        bottom += 1
    return left, top, right, bottom
