"""Run from the Hivemind folder: python tests/test_inventory_scan.py"""
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from PIL import Image, ImageDraw, ImageFont

from bss_grid import GridItem, find_label, grid_cells, load_icons, match_icon, read_grid, read_label, rows_joined, _icons, ICON_DIR
from bss_inventory_match import find_cards, load_digit_templates, missing_cards, name_band, process_image, read_quantity
from bss_learn import read_name
from bss_scan import count_without_amounts
from bss_tables import inventory_rows
from bss_roblox_window import STRIP_WIDTH_FRACTION, detect_layout, find_grid_box, grid_centre

LIST_VIEW = [("Ticket", 3928), ("Sprinkler Builder", None), ("Gumdrops", 800), ("Coconut", 158), ("Stinger", 315),
             ("Snowflake", 11), ("Micro-Converter", 127)]


def strip(name):
    picture = Image.open(HERE / "pictures" / f"{name}.png").convert("RGB")
    return picture.crop((0, 0, round(picture.width * STRIP_WIDTH_FRACTION), picture.height))


shot, digits = strip("list_view"), load_digit_templates()
read = [(read_name(name_band(shot, card)), read_quantity(shot, card, digits)[1]) for card in find_cards(shot)]
assert read == LIST_VIEW, read
assert detect_layout(shot).scale == 1 and grid_centre(shot) is None and find_grid_box(shot)[2] is False

grid = strip("grid_view")
assert detect_layout(grid) is None and grid_centre(grid) is not None and find_grid_box(grid)[2] is True
cells = grid_cells(grid)
assert len(cells) == 9 and all(len(row) == 4 for row in cells), cells
assert read_quantity(grid.crop(cells[0][0]), (0, 40, 69), digits)[1] == 3928
icons = [_icons(grid, row) for row in cells]
assert rows_joined(icons[:6], icons[4:]) == 2 and rows_joined(icons[:4], icons[4:]) == 0 and rows_joined([], icons) == 0
hovered, (x, y, _, _) = grid.copy(), cells[1][1]
draw = ImageDraw.Draw(hovered)
draw.rectangle((x + 40, y + 40, x + 160, y + 60), fill=(20, 20, 20))
draw.text((x + 46, y + 42), "Field Dice", fill="white", font=ImageFont.truetype("arialbd.ttf", 14))
draw.ellipse((310, y, 400, y + 60), fill="white")   # a player moving past the menu
assert find_label(grid, grid, cells[1][1], cells[1]) is None
assert read_label(find_label(grid, hovered, cells[1][1], cells[1])) == "Field Dice"

# With no labels at all, the saved pictures name everything, but never guess between the two identical bears.
by_picture = list(read_grid([GridItem(grid.crop(cell), None) for row in cells for cell in row], digits))
assert len(by_picture) == 36 and by_picture[:3] == ["Ticket", "Sprinkler Builder", "Gumdrops"], by_picture
assert match_icon(Image.open(ICON_DIR / "Gingerbread Bear.png").convert("RGB"), load_icons()) is None

found, unread = {}, {"Sprinkler Builder": "", "Bear Bee Jelly": "", "Glue": ""}
count_without_amounts(found, unread)
assert found == {"Sprinkler Builder": 1, "Bear Bee Jelly": 0} and unread == {"Glue": ""}

scan = [["Honey", "36,143 (36.14 K)"], ["Glue", "178"], ["Oil", "no amount shown"], ["Coconut", "0 (none in your items)"], ["Blue Extract", "1,095"]]
assert [r[0] for r in inventory_rows(scan)] == ["Honey", "Glue", "Oil", "Coconuts", "Blue Extract"]
assert [r[0] for r in inventory_rows(scan, column=1)] == ["Coconuts", "Glue", "Blue Extract", "Honey", "Oil"]
assert [r[0] for r in inventory_rows(scan, column=1, descending=True)] == ["Honey", "Blue Extract", "Glue", "Coconuts", "Oil"]
assert [r[0] for r in inventory_rows(scan, " EX ", 0)] == ["Blue Extract"] and inventory_rows(scan, "zzz") == []

# The Aged Gingerbread Bear's description reaches the card's edge, which used to hide the whole card.
long_text = Image.open(HERE / "pictures" / "long_text.png").convert("RGB")
rows = process_image(long_text)
assert ("Aged Gingerbread Bear", 120) in [(row["name"], row["qty"]) for row in rows], rows
cards = [row["card"] for row in rows]
assert not missing_cards(cards) and missing_cards(cards[:2] + cards[3:])
print("inventory scan: all good")
