"""The renderer should be testable offline without a token or Telegram client."""
from io import BytesIO

import pytest
from PIL import Image, ImageColor, ImageChops

import colors
import visual


def decode(raw):
    assert isinstance(raw, bytes)
    assert 500 < len(raw) < 3 * 1024 * 1024
    image = Image.open(BytesIO(raw))
    assert image.format == "PNG" and image.mode == "RGB"
    image.load()
    return image


def test_visual_sections_localized():
    for key in visual.SECTIONS:
        ru = visual.banner(key, "ru")
        assert decode(ru).size == (1280, 570)
        en = visual.banner(key, "en")
        assert en != ru and decode(en).size == (1280, 570)


def test_swatches_and_selection():
    plain = visual.palette()
    changed = visual.palette([0, 6, 18])
    assert changed != plain
    assert changed == visual.palette([18, 6, 0, 0])
    assert changed != visual.palette([0, 6, 18], "en")
    assert decode(plain).size == (1200, 1320)
    for i in range(len(colors.COLORS)):
        # Swatches and cards share the same calibrated display stops.
        c = colors.card_color(i)
        wash, mask = visual._wash(i, 545, 96)
        assert mask.getpixel((0, 0)) == 0
        center = wash.getpixel((272, 48))
        assert max(abs(x - y) for x, y in zip(center, ImageColor.getrgb(c.hex))) <= 2


@pytest.mark.parametrize("indices", [[-1], [19], [0, 1, 2, 3]])
def test_palette_bounds(indices):
    with pytest.raises(ValueError):
        visual.palette(indices)


def test_results_width_and_order():
    assert visual.card("snowy") == visual.cards(["@snowy"])
    assert visual.card("snowy") != visual.card("snowy", "en")
    names = ["snowy", "noir", "lumen", "iris", "quan", "sera"]
    for n in range(1, 7):
        assert decode(visual.cards(names[:n])).width == 1200
    assert visual.cards(names) == visual.cards(names + ["ignored"])
    assert visual.cards(names) != visual.cards(list(reversed(names)))
    assert decode(visual.cards(["w" * 32] * 6)).height > decode(visual.cards(names)).height
    for invalid in [[], ["a" * 33], ["<b>"], ["line\nbreak"]]:
        with pytest.raises(ValueError):
            visual.cards(invalid)


@pytest.mark.parametrize("name, index, rim, top, upper, gem", [
    ("pizdalic", 14, "#87583A", "#91654A", "#9D755B", "#7A4E33"),
    ("upsnowy", 15, "#080808", "#111112", "#1A1A1C", "#262628"),
])
def test_reference_card(name, index, rim, top, upper, gem):
    """Measure clear points and a pattern, not text, against supplied JPEGs."""
    assert colors.color_index(name) == index
    image = decode(visual.card(name))
    assert image.size == (1200, 648)
    for xy, expected in (((0, 0), rim), ((600, 0), top), ((600, 227), upper),
                         ((120, 480), gem)):
        target = ImageColor.getrgb(expected)
        assert max(abs(a - b) for a, b in zip(image.getpixel(xy), target)) <= 5


def test_each_tile_has_signature(monkeypatch):
    names = ["upsnowy", "pizdalic", "orbit", "eden", "muse", "lumen"]
    assert visual.BOT_HANDLE == "@NameLumebot"
    solo, grid = decode(visual.card(names[0])), decode(visual.cards(names))
    monkeypatch.setattr(visual, "BOT_HANDLE", "")
    delta = ImageChops.difference(solo, decode(visual.card(names[0])))
    left, top, right, bottom = delta.getbbox()
    assert 750 < left < right < 1200 and 550 < top < bottom < 648
    delta = ImageChops.difference(grid, decode(visual.cards(names)))
    for y in (115, 440, 765):
        for x in (30, 610):
            assert delta.crop((x + 280, y + 250, x + 560, y + 305)).getbbox()


def test_cache_isolation_and_bright_title():
    before = visual.card("orbit")
    assert colors.card_color(colors.color_index("orbit")).name == "Amber"
    visual.card("spring")  # Different handle, same background.
    assert visual.card("orbit") == before
    center = decode(before).crop((300, 270, 900, 380))
    assert center.getextrema()[0][0] < 15

