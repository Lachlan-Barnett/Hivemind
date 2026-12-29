import json
import sys
from pathlib import Path

from bss_abort import arm, photos_first, release, taking_photos, wait
from bss_data import game_list_key
from bss_honey import honey_with_short_form, read_honey_photos, take_honey_photo
from bss_inventory_match import (
    FULL_NAME_BAND_MIN_HEIGHT, band_difference, build_debug_image, find_cards, load_digit_templates, load_name_templates, missing_cards,
    name_band,
    process_image, record_positions,
)
from bss_grid import amounts_agree, photograph_grid, read_grid
from bss_learn import UnknownCards, UnreadAmounts, name_unmatched_cards
from bss_roblox_window import capture_strip, ensure_items_menu_open, focus_roblox, scroll_notches, set_grid_view
from window_place import put_back
from app_paths import APP_DIR

SCREENSHOT_DIR = APP_DIR / "screenshots" / "inventory"
BOTTOM_NOTCHES = 150
INITIAL_SETTLE_SECONDS = 0.2
SCROLL_NOTCHES = 6
MAX_SCREENS = 30
SETTLE_SECONDS = 0.1
SAME_CARD_MAX_DIFF = 6.0
NONE_LEFT = "0 (none in your items)"
NO_AMOUNT = "no amount shown"
JELLY = " Bee Jelly"
ALWAYS_ONE = "Sprinkler Builder"


def clear_old_screenshots():
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    for pattern in ("shot_*.png", "grid_*.png", "hover_*.png"):
        for old in SCREENSHOT_DIR.glob(pattern):
            old.unlink()


def full_bands(im):
    return [name_band(im, c) for c in find_cards(im) if c[1] - c[0] >= FULL_NAME_BAND_MIN_HEIGHT]


def overlaps(previous, current):
    prev_bands = full_bands(previous)
    if not prev_bands:
        return True
    top = prev_bands[0]
    return any(band_difference(top, band) <= SAME_CARD_MAX_DIFF for band in full_bands(current))


def print_table(rows):
    width = max(len("item"), *(len(name) for name, _ in rows)) if rows else len("item")
    print(f"{'item':<{width}} amount")
    print(f"{'-' * width} {'-' * 6}")
    for name, amount in rows:
        print(f"{name:<{width}} {amount}")
    if not rows:
        print("(none)")
    print()


def list_moved(before, after):
    a, b = find_cards(before), find_cards(after)
    if [c[0] for c in a] != [c[0] for c in b]:
        return True
    return any(band_difference(name_band(before, x), name_band(after, y)) > SAME_CARD_MAX_DIFF for x, y in zip(a, b))


def scroll_to_bottom(layout):
    before = layout.to_reference(capture_strip())
    scroll_notches(-BOTTOM_NOTCHES)
    wait(INITIAL_SETTLE_SECONDS)
    bottom = layout.to_reference(capture_strip())
    for attempt in (1, 2):
        scroll_notches(attempt)
        wait(SETTLE_SECONDS)
        if list_moved(bottom, layout.to_reference(capture_strip())):
            break
    else:
        sys.exit("The Items list didn't move when scrolled -- make sure the mouse can reach the game and re-run.")
    scroll_notches(-BOTTOM_NOTCHES)
    wait(SETTLE_SECONDS)
    if not list_moved(before, bottom):
        print("  (the list was already at the bottom)")


def capture_all_screens(layout):
    scroll_to_bottom(layout)
    shots, step, prev_shot, retried, gaps = [], SCROLL_NOTCHES, None, False, False
    for _ in range(MAX_SCREENS):
        shot = layout.to_reference(capture_strip())
        if prev_shot is not None and not list_moved(prev_shot, shot):
            scroll_notches(step)
            wait(SETTLE_SECONDS)
            shot = layout.to_reference(capture_strip())
            if not list_moved(prev_shot, shot):
                break
        if prev_shot is not None and not overlaps(prev_shot, shot):
            if not retried:
                print("  that scroll may have skipped items -- stepping back and scrolling less")
                scroll_notches(-(step // 2))
                wait(SETTLE_SECONDS)
                step = max(step - 2, 1)
                shot = layout.to_reference(capture_strip())
                retried = True
            else:
                print("  warning: this screen doesn't overlap the last one, some items may have been missed")
                gaps = True
        shots.append(shot)
        prev_shot = shot
        scroll_notches(step)
        wait(SETTLE_SECONDS)
    return shots, gaps


def read_photos(shots, tracked, unknown, unread_amounts):
    name_templates, digit_templates = load_name_templates(), load_digit_templates()
    found, unread, positions, cards, hidden = {}, {}, {}, {}, False
    for n, shot in enumerate(shots):
        photos_first()
        out = SCREENSHOT_DIR / f"shot_{n + 1:02d}.png"
        shot.save(out)
        rows = process_image(shot, name_templates, digit_templates)
        if name_unmatched_cards(shot, rows, name_templates):
            rows = process_image(shot, name_templates, digit_templates)
        unknown.collect(shot, rows)
        if missing_cards([r["card"] for r in rows]) or any(r["name"] is None for r in rows):
            hidden = True
            print("  a card here wasn't recognised, so nothing will be marked as run out from this round")
        rows = [r for r in rows if r["name"]]
        # Some cards never show an amount (tools, jellies you've run out of), so only ask about those if they're needed.
        unread_amounts.collect(shot, [r for r in rows if r["qty_raw"] or r["name"] in tracked])
        for row in rows:
            cards.setdefault(row["name"], (shot, row["card"]))
        build_debug_image(shot, rows).save(out.with_name(out.stem + "_debug.png"))
        record_positions(positions, rows, n)

        print(f"photo {n + 1} saved as '{out.name}'")
        read_here = []
        for row in rows:
            if row["qty"] is None:
                unread[row["name"]] = row["qty_raw"]
                read_here.append(f"{row['name']}=?")
            else:
                found[row["name"]] = row["qty"]
                read_here.append(f"{row['name']}={row['qty']}")
        print(f"resources: {', '.join(read_here)}" if read_here else "no resources read")
        print()
    return found, unread, positions, cards, hidden


def report(honey, found, unread, positions, tracked, last_scan_path, gone=()):
    read_rows = sorted(((name, f"{qty:,}") for name, qty in found.items()), key=lambda r: positions[r[0]])
    gone_rows = [(name, NONE_LEFT) for name in sorted(gone, key=game_list_key)]
    honey_row = [("Honey", honey_with_short_form(honey))] if honey is not None else []
    not_read = [(name, f"read '{raw}'" if raw else NO_AMOUNT) for name, raw in unread.items() if name not in found]
    not_read.sort(key=lambda r: positions[r[0]])
    not_seen = [(name, "not seen") for name in sorted(tracked - set(found) - set(unread) - set(gone), key=game_list_key)]

    honey_missing = [("Honey", "not read")] if honey is None else []
    last_scan_path.write_text(json.dumps(honey_row + read_rows + gone_rows + not_read, indent=2), encoding="utf-8")

    print("===== Resources Read =====")
    print_table(honey_row + read_rows + gone_rows)
    print("===== Resources Not Read =====")
    print_table(honey_missing + not_read + not_seen)


def reread_saved_photos(honey, tracked, inventory_path, last_scan_path):
    from PIL import Image

    name_templates, digit_templates = load_name_templates(), load_digit_templates()
    found, unread, positions = {}, {}, {}
    shots = sorted(p for p in SCREENSHOT_DIR.glob("shot_*.png") if not p.stem.endswith("_debug"))
    for n, path in enumerate(shots):
        rows = [r for r in process_image(Image.open(path).convert("RGB"), name_templates, digit_templates)
                if r["name"]]
        record_positions(positions, rows, n)
        for row in rows:
            if row["qty"] is None:
                unread[row["name"]] = row["qty_raw"]
            else:
                found[row["name"]] = row["qty"]
    count_without_amounts(found, unread)
    # These are only the list's photos, so keep what Grid View filled in and what the rounds still disagree on.
    before = dict(json.loads(last_scan_path.read_text(encoding="utf-8"))) if last_scan_path.exists() else {}
    for name in set(found) | set(unread):
        amount = before.get(name, "")
        if amount.startswith("read '") and " or " in amount:
            found.pop(name, None)
            unread[name] = amount[len("read '"):-1]
        elif name not in found and amount.replace(",", "").isdigit():
            found[name] = int(amount.replace(",", ""))
    inventory = json.loads(inventory_path.read_text(encoding="utf-8")) if inventory_path.exists() else {}
    inventory.update(found)
    inventory_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    gone = [name for name in unseen(tracked, found, unread) if inventory.get(name) == 0]
    report(honey, found, unread, positions, tracked, last_scan_path, gone)
    return inventory, found


def run_scan(tracked, inventory_path, last_scan_path, on_photos=None):
    with taking_photos():
        arm()
        window, placement = focus_roblox()
        try:
            photos = take_photos()
        finally:
            put_back(window._hWnd, placement)
            release()
    if on_photos is not None:
        on_photos()
    return read_scan(photos, tracked, inventory_path, last_scan_path)


def take_photos():
    clear_old_screenshots()
    print("===== Taking Photos =====")
    honey_shots = [take_honey_photo()]
    layout, was_grid = ensure_items_menu_open()
    shots, gaps = capture_all_screens(layout)
    print(f"round 1: {len(shots)} photos of the list" + (" (a scroll may have skipped some)" if gaps else ""))
    grid, grid_whole = [], False
    if set_grid_view(True):
        grid, grid_whole = photograph_grid(SCREENSHOT_DIR)
        print(f"round 2: {len(grid)} items photographed in Grid View" + ("" if grid_whole else " (a scroll may have skipped some)"))
        if not was_grid:   # shortcut: a scan stopped with Esc leaves the menu in whichever view it was using
            set_grid_view(False)
    else:
        print("round 2 skipped: couldn't find the Grid View box")
    honey_shots.append(take_honey_photo())
    print("all photos taken -- the game is yours again\n")
    return honey_shots, shots, gaps, grid, grid_whole


def read_grid_round(grid, found, unread, positions, cards, unread_amounts):
    """Fills in what the list round missed. Where the two rounds disagree, the player is asked. Returns the names seen."""
    if not grid:
        return set()
    print("===== Reading Grid View =====")
    seen = read_grid(grid, load_digit_templates())
    print(f"{len(seen)} of {len(grid)} items named")
    for order, (name, item) in enumerate(seen.items()):
        positions.setdefault(name, (1, order))
        if item.qty is None:
            if name not in found:
                unread.setdefault(name, item.raw)
        elif name not in found:
            found[name] = item.qty
            print(f"filled in from Grid View: {name}={item.qty}")
        elif amounts_agree(found[name], item.qty):
            found[name] = item.qty
        else:
            print(f"the rounds disagree on {name}: list {found[name]}, grid {item.qty}")
            unread[name] = f"{found.pop(name)} or {item.qty}"
            unread_amounts.add(name, *cards[name])
    print()
    return set(seen)


def read_scan(photos, tracked, inventory_path, last_scan_path):
    honey_shots, shots, gaps, grid, grid_whole = photos
    honey = read_honey_photos(honey_shots)
    unknown, unread_amounts = UnknownCards(), UnreadAmounts()
    old = json.loads(inventory_path.read_text(encoding="utf-8")) if inventory_path.exists() else {}
    print("===== Reading The List =====")
    found, unread, positions, cards, hidden = read_photos(shots, tracked, unknown, unread_amounts)
    seen = read_grid_round(grid, found, unread, positions, cards, unread_amounts)
    count_without_amounts(found, unread)
    print("===== End Of Photos =====\n")
    unread_amounts.forget(found)

    # Something missing from a round that saw everything has run out, so it's 0 now.
    # If neither round is sure it saw everything, the old amount is kept and it's listed as not seen.
    complete = not (gaps or hidden) or (grid_whole and len(seen) == len(grid) > 0)
    owned_before = {name for name, amount in old.items() if amount}
    gone = unseen(tracked | owned_before, found, unread) if complete else []
    if gone:
        print(f"none left of: {', '.join(sorted(gone, key=game_list_key))}\n")
    inventory = dict(old)
    inventory.update(found)
    inventory.update({name: 0 for name in gone})
    if honey is not None:
        inventory["Honey"] = honey
    inventory_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    report(honey, found, unread, positions, tracked, last_scan_path, gone)
    return inventory, unknown, unread_amounts, honey


def count_without_amounts(found, unread):
    """A bee jelly you've run out of stays in the menu with no amount on it, so that means 0. You only ever have one Sprinkler Builder."""
    for name in [n for n, raw in unread.items() if not raw and (n.endswith(JELLY) or n == ALWAYS_ONE) and n not in found]:
        found[name] = 1 if name == ALWAYS_ONE else 0
        del unread[name]


def unseen(tracked, found, unread):
    return [name for name in tracked if name != "Honey" and name not in found and name not in unread]
