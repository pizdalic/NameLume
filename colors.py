"""Collectible username *prediction*, not peer/profile/gift colors. See COLORS.md."""
from typing import NamedTuple

COLOR_VERIFIED = False  # No matching release code from Telegram yet.
COLOR_MODEL = "java32-floor19-v1"
PALETTE_SOURCE = "https://gramnews.org/assets/UsernameColor-BfRzwZmV.js"


class Color(NamedTuple):
    name: str
    hex: str  # radial gradient center
    edge: str
    pattern: str
    text: str

    @property
    def center(self) -> str:
        return self.hex


COLORS = (
    Color("Light Olive", "#C2AF64", "#887E45", "#594C04", "#F5EBBC"),
    Color("Amber", "#DAB345", "#B1802A", "#7A3100", "#FFEDC7"),
    Color("Malachite", "#95B457", "#3D9755", "#046B06", "#C2EFBE"),
    Color("Emerald", "#78C585", "#42A171", "#006532", "#B9F9D9"),
    Color("Pacific Cyan", "#5ABEA6", "#3D95BA", "#02648D", "#B6EFFF"),
    Color("Navy Blue", "#6C9EDD", "#5C6EC9", "#1239A2", "#D3E1FF"),
    Color("Electric Indigo", "#A980F3", "#5B62D8", "#3722AB", "#D8D8FF"),
    Color("Electric Purple", "#CA70C6", "#9662D4", "#620FB4", "#EBCEFF"),
    Color("Mexican Pink", "#E36692", "#C9497C", "#750230", "#FFD6E6"),
    Color("Fire Engine", "#F05F4F", "#C43949", "#690009", "#FFB7A6"),
    Color("Burgundy", "#A35E66", "#6D414A", "#340307", "#E7BCC0"),
    Color("Coral Red", "#DA896B", "#C4654F", "#891200", "#FFD9D2"),
    Color("Steel Grey", "#97A2AC", "#63727C", "#334552", "#DFE4E8"),
    Color("Pine Green", "#6BA97C", "#3E7970", "#0B4833", "#D8F5E5"),
    Color("Chocolate", "#A46E58", "#74443B", "#3E0A02", "#E4B6AC"),
    Color("Black", "#363738", "#0E0F0F", "#6C6868", "#8C8F91"),
    Color("Indigo Dye", "#537991", "#416479", "#031B29", "#C2DCEE"),
    Color("Neon Blue", "#7596F9", "#6862E4", "#2828BC", "#CFDDFF"),
    Color("Grape", "#9D74C1", "#794DA0", "#3E0A6B", "#E0BDFE"),
)


def card_color(index: int) -> Color:
    """Display tones fitted to reference JPEGs, not Telegram metadata.

    Keep the four original backdrop values and the hash model independent
    of the card design. Match by name: gift backdrop IDs are not these indices.
    """
    color = COLORS[index]
    if color.name == "Chocolate":
        return color._replace(hex="#A07A62", edge="#87583A")
    if color.name == "Black":
        return color._replace(hex="#1E1E20", edge="#080808")
    return color


def _signed32(acc: int) -> int:
    return ((acc + 0x80000000) & 0xFFFFFFFF) - 0x80000000


def java_string_hash(raw: str) -> int:
    """Raw Java String.hashCode, including surrogate pairs; no normalization."""
    if raw.isascii():
        units = raw.encode("ascii")
    else:
        import struct
        units = (u for u, in struct.iter_unpack(">H", raw.encode("utf-16-be", "surrogatepass")))
    acc = 0
    for unit in units:
        acc = (31 * acc + unit) & 0xFFFFFFFF
    return _signed32(acc)


def java_hash(name: str) -> int:
    """Hash a normalized username, optionally with one leading @. Validate upstream."""
    return java_string_hash(name.strip().removeprefix("@").lower())


def index_from_hash(signed: int) -> int:
    """Accept signed, unsigned, or unbounded accumulators; reduce only after int32."""
    return _signed32(signed) % len(COLORS)


def color_index(name: str) -> int:
    return index_from_hash(java_hash(name))
