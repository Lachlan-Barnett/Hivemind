import math

from PIL import Image, ImageDraw

HONEY = (245, 184, 46, 255)
HONEY_DARK = (176, 116, 8, 255)
INK = (22, 24, 29, 255)
PAPER = (255, 247, 214, 255)
TICK = (62, 168, 96, 255)


def _hexagon(cx, cy, radius):
    return [(cx + radius * math.cos(math.radians(60 * i - 30)), cy + radius * math.sin(math.radians(60 * i - 30)))
            for i in range(6)]


def make_icon(size=256):
    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    centre = big / 2
    line = round(big * 0.025)
    draw.polygon(_hexagon(centre, centre, big * 0.48), fill=HONEY_DARK)
    draw.polygon(_hexagon(centre, centre, big * 0.43), fill=HONEY)
    draw.rounded_rectangle([centre - big * 0.2, centre - big * 0.25, centre + big * 0.2, centre + big * 0.25],
                           radius=big * 0.03, fill=PAPER, outline=INK, width=line)
    for dy in (-0.14, 0, 0.14):
        y = centre + big * dy
        draw.line([(centre - big * 0.14, y), (centre - big * 0.1, y + big * 0.035), (centre - big * 0.04, y - big * 0.04)],
                  fill=TICK, width=round(line * 1.3), joint="curve")
        draw.line([(centre + big * 0.01, y), (centre + big * 0.14, y)], fill=INK, width=line)
    return image.resize((size, size), Image.LANCZOS)
