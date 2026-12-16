"""NameLume artwork. Render in a worker thread; all entry points return PNG bytes."""
from functools import lru_cache
from io import BytesIO
from itertools import islice
from pathlib import Path
import math
import re

from PIL import ImageColor, Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

import colors

ASSETS = Path(__file__).resolve().parent / "assets"
BOT_HANDLE = "@NameLumebot"
PAPER, WHITE, MUTED, CYAN = "#030513", "#f7f9ff", "#b6c4df", "#66eeff"
SECTIONS = {
    # Two lines stay short enough to work at phone thumbnail size.
    "welcome": ("NameLume", "Имя в твоём цвете", "NameLume", "A name in your color"),
    "home": ("Главное меню", "С чего начнём?", "Main menu", "Where shall we start?"),
    "search": ("Поиск", "Цвет, длина и шаблон", "Search", "Color, length and pattern"),
    "check": ("Проверка цвета", "Одно имя или целый список", "Color check", "One name or an entire list"),
    "quick": ("Быстрый старт", "Имена без настройки фильтров", "Quick picks", "Names without the setup"),
    "favorites": ("Избранное", "Сохранённые юзернеймы", "Favorites", "Your saved usernames"),
    "history": ("История", "Вернись к прошлому поиску", "History", "Revisit a search"),
    "settings": ("Настройки", "Язык и вид выдачи", "Settings", "Language and results"),
    "info": ("О боте", "Как устроен подбор имён", "About", "How name matching works"),
    "admin": ("Управление", "Задачи и статистика", "Admin", "Jobs and statistics"),
    "presets": ("Пресеты", "Готовые наборы фильтров", "Presets", "Ready-made filters"),
}


def _en(lang):
    return str(lang).lower().startswith("en")


def _png(image):
    file = BytesIO()
    image.save(file, "PNG", compress_level=3)
    return file.getvalue()


def _font(size, face="Bold"):
    family = {"Bold": "DejaVuSans-Bold", "Book": "DejaVuSans", "Mono": "DejaVuSansMono"}
    return ImageFont.truetype(family[face] + ".ttf", size)


def _label(draw, x, y, text, size, width, color=WHITE, face="Bold", anchor="lm"):
    font = _font(size, face)
    n = font.getlength(text)
    if n > width:
        font = _font(max(10, int(size * width / n) - 1), face)
    draw.text((x, y), text, font=font, anchor=anchor, fill=color)


def _mark(draw, x, y):
    """Three slanted crystal facets form the studio's secondary mark."""
    for i, tint in enumerate((CYAN, "#6a9aff", "#b99bff")):
        a = x + 17 * i
        draw.polygon([(a, y + 18), (a + 11, y - 18), (a + 23, y - 18), (a + 12, y + 18)], tint)


def _brand(draw, x, y, label="NameLume"):
    _mark(draw, x, y)
    _label(draw, x + 75, y, label, 33, 470)


def _spectrum(draw, x, y):
    for i in range(len(colors.COLORS)):
        a = x + 30 * i
        draw.rounded_rectangle((a, y, a + 21, y + 16), 6, colors.card_color(i).hex)


@lru_cache(maxsize=1)
def _prism():
    with Image.open(ASSETS / "prism.png") as original:
        return ImageOps.fit(original.convert("RGB"), (570, 570), Image.Resampling.LANCZOS)


def _symbol(section):
    """Section-specific icon masks on a 500-unit grid."""
    mask = Image.new("L", (500, 500))
    d = ImageDraw.Draw(mask)

    def bar(points, width, fill=255):
        d.line(points, fill=fill, width=width, joint="curve")
        r = width // 2
        for x, y in (points[0], points[-1]):
            d.ellipse((x - r, y - r, x + r, y + r), fill)

    if section == "search":
        d.ellipse((47, 47, 365, 365), outline=255, width=63)
        bar([(324, 324), (435, 435)], 66)
    elif section == "check":
        for i in range(3):
            y = 44 + 133 * i
            d.rounded_rectangle((56, y, 444, y + 99), 48, 255)
            d.ellipse((92 + i * 120, y + 24, 143 + i * 120, y + 75), 0)
    elif section == "quick":
        d.polygon([(298, 20), (64, 283), (213, 283), (165, 478),
                   (436, 177), (275, 177), (327, 20)], 255)
    elif section == "favorites":
        d.polygon([(250 + 218 * math.sin(i * math.pi / 5) * (0.54 if i % 2 else 1),
                    267 - 218 * math.cos(i * math.pi / 5) * (0.54 if i % 2 else 1))
                   for i in range(10)], 255)
    elif section == "history":
        d.ellipse((45, 45, 455, 455), outline=255, width=48)
        bar([(240, 150), (240, 253), (322, 304)], 44)
    elif section == "settings":
        for i, x in enumerate((180, 328, 210)):
            y = 118 + 132 * i
            bar([(70, y), (430, y)], 38)
            d.ellipse((x - 57, y - 57, x + 57, y + 57), 255)
            d.ellipse((x - 17, y - 17, x + 17, y + 17), 0)
    elif section == "info":
        d.ellipse((45, 45, 455, 455), outline=255, width=47)
        d.ellipse((217, 134, 283, 200), 255)
        bar([(250, 254), (250, 342)], 56)
    elif section == "admin":
        d.polygon([(250, 30), (430, 98), (420, 290), (374, 382), (250, 460),
                   (126, 382), (80, 290), (70, 98)], 255)
        bar([(169, 235), (228, 295), (339, 178)], 43, 0)
    elif section == "presets":
        for x in (65, 265):
            for y in (65, 265):
                d.rounded_rectangle((x, y, x + 168, y + 168), 45, 255)
    return mask

def _sculpture(section):
    if section in ("home", "welcome"):
        return _prism()
    mask = _symbol(section)
    under = Image.new("L", (570, 570))
    under.paste(mask, (35, 29))
    # Halo, extrusion and three interference highlights. Views are cached, so
    # neither this pass nor the typography runs on repeated menu navigation.
    glow = under.filter(ImageFilter.GaussianBlur(41))
    out = ImageOps.colorize(glow, PAPER, "#1c4094")
    field = Image.new("RGB", (36, 36))
    for j in range(36):
        for i in range(36):
            u, v = i / 35, j / 35
            w = u * .64 + v * .36
            spec = sum(math.exp(-((w - k) / s) ** 2) for k, s in
                       ((.25, .055), (.49, .025), (.78, .052)))
            field.putpixel((i, j), tuple(min(255, int(k + spec * q)) for k, q in
                           ((45 + 155 * u ** 2, 134), (241 - 155 * u, 100), (255, 0))))
    glass = field.resize(out.size, Image.Resampling.BICUBIC)
    for n in range(18, 0, -3):
        side = ImageChops.offset(under, 0, n)
        out.paste(Image.blend(Image.new("RGB", out.size, "#150264"), glass, .15 + n / 43), (0, 0), side)
    out.paste(glass, (0, 0), under)
    for dx, dy, tint in ((-5, -8, "#4753ce"), (2, 4, "#dcffff")):
        edge = ImageChops.subtract(under, ImageChops.offset(under, dx, dy))
        out.paste(tint, (0, 0, *out.size), edge.filter(ImageFilter.GaussianBlur(1.5)))
    return out.filter(ImageFilter.GaussianBlur(.65))


@lru_cache(maxsize=24)
def banner(section="home", lang="ru"):
    """1280 × 570 PNG using the glass @ and custom section icons."""
    section = {"fav": "favorites", "favs": "favorites", "about": "info",
               "color": "check", "colors": "check", "fast": "quick"}.get(section, section)
    if section not in SECTIONS:
        section = "home"
    bg = Image.new("RGB", (1280, 570), PAPER)
    fade = Image.new("L", (570, 570), 255)
    shade = ImageDraw.Draw(fade)
    for x in range(50):
        shade.rectangle((x, x, 569 - x, 569 - x), outline=int(255 * x / 50))
    bg.paste(_sculpture(section), (690, 0), fade)
    d = ImageDraw.Draw(bg)
    title, subtitle = SECTIONS[section][2:4] if _en(lang) else SECTIONS[section][:2]
    welcome = section == "welcome"
    _brand(d, 68, 87, ("Username studio" if _en(lang) else "Студия имён") if welcome else "NameLume")
    _label(d, 61, 249, title, 98, 623)
    _label(d, 68, 351, subtitle, 42, 627, MUTED, "Book")
    _spectrum(d, 68, 473)
    return _png(bg)


def _notice(lang):
    if colors.COLOR_VERIFIED:
        return "19 colors" if _en(lang) else "19 цветов"
    return "Estimated colors" if _en(lang) else "Примерные цвета"


@lru_cache(maxsize=1)
def _ramp():
    """Elliptical radius in normalized image coordinates, shared by every size."""
    # A small symmetric field upsampled by Pillow avoids per-output-pixel
    # Python loops. On a 1.85:1 card the color at top center is about 57%
    # of the way to the rim; the side midpoints are roughly 91% there.
    field = Image.new("L", (201, 201))
    field.putdata([
        min(255, round(255 * math.hypot((x - 100) / 110, (y - 100) / 174)))
        for y in range(201) for x in range(201)
    ])
    return field


@lru_cache(maxsize=22)
def _wash(index, width, height):
    color = colors.card_color(index)
    ramp = _ramp().resize((width, height), Image.Resampling.BICUBIC)
    bg = ImageOps.colorize(ramp, color.hex, color.edge)
    mask = Image.new("L", (width, height))
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, width - 1, height - 1), radius=min(27, height // 5), fill=255)
    return bg, mask


def _ink(color):
    """Use dark labels on bright gradients, including digital amber and cyan."""
    r, g, b = ImageColor.getrgb(color.hex)
    return PAPER if r * .2126 + g * .7152 + b * .0722 > 132 else WHITE


def _check(draw, x, y):
    draw.ellipse((x - 23, y - 23, x + 23, y + 23), WHITE)
    draw.line([(x - 11, y), (x - 3, y + 8), (x + 12, y - 8)], "#122439", 6, "curve")


def palette(selected=(), lang="ru"):
    """One view displays the entire catalog in the same order as the buttons."""
    chosen = tuple(sorted(set(selected)))
    if len(chosen) > 3 or any(type(i) is not int or not 0 <= i < len(colors.COLORS) for i in chosen):
        raise ValueError("Choose zero to three palette indices")
    return _palette(chosen, _en(lang))


@lru_cache(maxsize=12)
def _palette(selected, english):
    bg = Image.new("RGB", (1200, 1320), PAPER)
    d = ImageDraw.Draw(bg)
    _brand(d, 46, 69)
    title = "Palette" if english else "Палитра"
    _label(d, 1150, 69, f"{title}   {len(selected)}/3", 42, 560, anchor="rm")
    for i, color in enumerate(colors.COLORS):
        x, y = 44 + 566 * (i % 2), 144 + 115 * (i // 2)
        wash, mask = _wash(i, 545, 96)
        bg.paste(wash, (x, y), mask)
        if i in selected:
            d.rounded_rectangle((x - 5, y - 5, x + 549, y + 100), radius=24, outline=WHITE, width=5)
            _check(d, x + 495, y + 48)
        ink = _ink(colors.card_color(i))
        _label(d, x + 24, y + 48, f"{i:02}", 31, 60, ink, "Mono")
        _label(d, x + 96, y + 47, color.name, 40, 353, ink)
    _label(d, 879, 1227, _notice("en" if english else "ru"), 32, 525, MUTED, "Book", "mm")
    return _png(bg)


def card(name, lang="ru"):
    return cards([name], lang)


_MOTIFS = {
    # Centered unit paths. Draw at 3x first so diagonal strokes stay smooth.
    "gem": [(-.5, -.18), (-.27, -.426), (.27, -.426), (.5, -.18), (0, .48)],
    "crown": [(-.5, .32), (-.5, -.24), (-.23, .008), (0, -.38),
              (.23, .008), (.5, -.24), (.5, .32)],
    "plane": [(-.5, -.024), (.5, -.39), (.254, .395), (.012, .194),
              (-.105, .365), (-.138, .128)],
    "star": [(math.sin(i * math.pi / 5) * (.224 if i % 2 else .5),
              -math.cos(i * math.pi / 5) * (.224 if i % 2 else .5)) for i in range(10)],
}
_STAMPS = (
    ("star", .19, .12, .035), ("gem", .5, .17, .066), ("crown", .81, .12, .037),
    ("plane", .07, .29, .052), ("crown", .31, .27, .052),
    ("plane", .69, .27, .052), ("star", .93, .29, .052),
    ("gem", .10, .74, .046), ("crown", .90, .74, .046),
    ("star", .25, .835, .045), ("plane", .75, .835, .045), ("plane", .5, .90, .045),
)


@lru_cache(maxsize=3)
def _pattern(width, height):
    factor = 3
    w, h = width * factor, height * factor
    # Wide rows keep the same vertical breathing room as single cards.
    unit = min(w, h * 1.85)
    mask = Image.new("L", (w, h))
    draw = ImageDraw.Draw(mask)
    for symbol, x, y, size in _STAMPS:
        draw.polygon([(x * w + u * unit * size, y * h + v * unit * size)
                      for u, v in _MOTIFS[symbol]], 255)
    for x, y in ((.04, .55), (.16, .62), (.21, .38), (.40, .13), (.42, .82)):
        r = .0038 * unit
        for cx in (x * w, (1 - x) * w):
            draw.ellipse((cx - r, y * h - r, cx + r, y * h + r), 242)
    return mask.resize((width, height), Image.Resampling.LANCZOS)


def _title(draw, name, w, h, ink):
    """Fit the actual ink box, including @, underscores and descenders."""
    title = "@" + name
    size = int(h * .196)
    font = _font(size)
    max_width = .86 * w
    if font.getlength(title) > max_width:
        font = _font(int(size * max_width / font.getlength(title)))
    left, top, right, bottom = font.getbbox(title)
    x, y = round((w - right - left) / 2), round(h * .5 - (top + bottom) / 2)
    draw.text((x, y), title, fill=ink, font=font)
    # Flank short names only; leave uninterrupted margins around wider names.
    if right - left < .75 * w and w / h < 2:
        margin = min(.19 * w, x - .034 * w)
        for cx in (margin, w - margin):
            for cy, r in ((.452 * h, .006 * h), (.548 * h, .004 * h)):
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ink)
    return font.size


def _tint(base, ink, opacity):
    return tuple(round(b + (a - b) * opacity)
                 for b, a in zip(ImageColor.getrgb(base), ImageColor.getrgb(ink)))


def _tile(name, lang, width, height, solo):
    index = colors.color_index(name)
    color = colors.card_color(index)
    wash, mask = _wash(index, width, height)
    tile = wash.copy()  # Never draw onto a shared cached gradient.
    strength = .26 if index == 15 else .24
    pattern = _pattern(width, height).point(lambda a: round(a * strength))
    tile.paste(color.pattern, (0, 0, width, height), pattern)
    d = ImageDraw.Draw(tile)
    ink = _ink(color)
    font_size = _title(d, name, width, height, "white" if ink == WHITE else ink)
    length = f"{len(name)} chars" if _en(lang) else f"{len(name)} симв."
    if solo and not colors.COLOR_VERIFIED:
        length = ("Estimated color" if _en(lang) else "Прогноз цвета") + " · " + length
    # Secondary text is softer than the name without implying ownership,
    # availability, or that a generated handle has been minted.
    tint = _tint(color.hex, ink, .6 if solo and ink == WHITE else .86)
    subtitle_size = min(round(height * .056), round(font_size * .82))
    _label(d, width / 2, height * .64, length, subtitle_size,
           width * .72, tint, anchor="mm")
    footer = round(height * (.043 if solo else .059))
    inset = round(min(width * .028, height * .06))
    baseline = height - inset
    _label(d, inset, baseline, f"#{index} {color.name}", footer,
           width * .50, _tint(color.edge, ink, .68 if solo and ink == WHITE else .97), anchor="ls")
    _label(d, width - inset, baseline, BOT_HANDLE, footer, width * .405, ink, anchor="rs")
    return tile, mask


def cards(names, lang="ru"):
    """Render a full-bleed share card or a contact sheet of up to six names."""
    if isinstance(names, str):
        names = [names]
    names = [n.strip().removeprefix("@") for n in islice(names, 6)]
    if not names or any(not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", n) for n in names):
        raise ValueError("Expected one to six usernames")
    if len(names) == 1:
        return _png(_tile(names[0], lang, 1200, 648, True)[0])

    # Full-width rows preserve readability of long handles on small displays.
    stack = any(len(n) > 14 for n in names)
    rows = len(names) if stack else (len(names) + 1) // 2
    height = 336 if stack else 305
    bg = Image.new("RGB", (1200, 115 + rows * (height + 20) + 10), PAPER)
    d = ImageDraw.Draw(bg)
    _brand(d, 32, 57)
    _label(d, 1168, 57, _notice(lang), 32, 542, MUTED, "Book", "rm")
    offset = len(names) % 2
    for pos, name in enumerate(names):
        full = stack or (offset and pos == 0)
        width = 1140 if full else 560
        x = 30 + (0 if full else (pos + offset) % 2 * 580)
        y = 115 + (pos if stack else (pos + offset) // 2) * (height + 20)
        tile, mask = _tile(name, lang, width, height, False)
        bg.paste(tile, (x, y), mask)
    return _png(bg)


def build_assets():
    """Create reusable previews and covers; run from the project root."""
    ASSETS.mkdir(exist_ok=True, parents=True)
    (ASSETS / "avatar.png").write_bytes(_png(_prism()))
    for key in SECTIONS:
        (ASSETS / f"{key}.png").write_bytes(banner(key))
    (ASSETS / "palette.png").write_bytes(palette())
    (ASSETS / "card.png").write_bytes(card("snowy"))
    for name in ("upsnowy", "pizdalic"):
        (ASSETS / f"{name}.png").write_bytes(card(name))
    (ASSETS / "results.png").write_bytes(cards(["upsnowy", "pizdalic", "orbit", "eden", "muse", "lumen"]))


if __name__ == "__main__":
    build_assets()

