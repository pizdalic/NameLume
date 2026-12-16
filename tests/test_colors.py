"""Regression fixtures for the documented predictive model, not live API claims."""
import re
from random import Random

import pytest

from colors import COLORS, color_index, index_from_hash, java_hash, java_string_hash


@pytest.mark.parametrize("username,index,color", [
    ("green", 0, "Light Olive"),
    ("king", 1, "Amber"),
    ("panda", 2, "Malachite"),
    ("pool", 3, "Emerald"),
    ("silver", 4, "Pacific Cyan"),
    ("eagle", 5, "Navy Blue"),
    ("purple", 6, "Electric Indigo"),
    ("team", 7, "Electric Purple"),
    ("delta", 8, "Mexican Pink"),
    ("ghost", 9, "Fire Engine"),
    ("paris", 10, "Burgundy"),
    ("clark", 11, "Coral Red"),
    ("europe", 12, "Steel Grey"),
    ("kitty", 13, "Pine Green"),
    ("hacker", 14, "Chocolate"),
    ("boss", 15, "Black"),
    ("cool", 16, "Indigo Dye"),
    ("blair", 17, "Neon Blue"),
    ("elsa", 18, "Grape"),
])
def test_palette(username, index, color):
    assert len(COLORS) == 19
    assert color_index(username) == color_index(" @" + username.upper() + " ") == index
    assert COLORS[index].name == color
    assert all(re.fullmatch(r"#[0-9A-F]{6}", v) for v in COLORS[index][1:])


@pytest.mark.parametrize("username,expected,index", [
    ("@sNowY", 109592406, 7),
    ("snowyxx", -2055876394, 5),
    ("ysnowyv", -883839591, 15),
    ("absnowy", -1191206955, 2),
    ("polygenelubricants", -2147483648, 16),
    ("z" * 32, -863013888, 8),
])
def test_overflow(username, expected, index):
    assert java_hash(username) == expected
    assert color_index(username) == index
    assert index_from_hash(expected) == index_from_hash(expected & 0xFFFFFFFF) == index


def test_utf16_code_units():
    assert java_string_hash("") == 0
    assert java_string_hash("Aa") == java_string_hash("BB") == 2112
    assert java_string_hash("\U0001F600") == 0xD83D * 31 + 0xDE00
    assert java_string_hash("\ud800") == 0xD800
    assert index_from_hash(-1) == 18


def test_reference_polynomial():
    rng = Random(31)
    for length in range(4, 33):
        for _ in range(20):
            name = "a" + "".join(rng.choices("abz_c798", k=length - 2)) + "0"
            exact = sum(ord(c) * 31**i for i, c in enumerate(reversed(name)))
            signed = int.from_bytes((exact % 2**32).to_bytes(4, "big"), "big", signed=True)
            assert java_hash(name) == signed
            assert index_from_hash(exact) == signed % 19 == color_index(name)
