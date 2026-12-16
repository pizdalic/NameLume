"""Syntax profiles, option normalization, mask grammar and local contradictions."""
import re
import secrets
from string import ascii_lowercase as LETTERS, digits as DIGITS
from dictionaries import LISTS

VOWELS = "aeiou"
CONS = "".join(c for c in LETTERS if c not in VOWELS)
ALPHABET = LETTERS + DIGITS + "_"
TRI = ("digits", "underscore", "vowels", "repeats", "sequence", "repeat_digits", "mirror", "alternating")
PRESETS = ("palindrome", "blocks", "mirror", "repeat", "letters_seq", "digits_seq",
           "letters", "short", "pronounce", "english", "gaming", "rare", "minimal",
           "clean", "black", "neon", "four", "brand")
DICTIONARIES = ("all", *[k for k in LISTS if k != "all"])
POSITIONS = ("any", "start", "end", "middle", "inside", "at")
MODES = ("random", "sequential", "exhaustive", "dictionary", "mask")
CLASSES = {"L": LETTERS, "D": DIGITS, "V": VOWELS, "C": CONS, "?": ALPHABET, "_": "_"}
_LITERAL = re.compile("[a-z0-9_]{1,32}", re.I | re.ASCII)


def valid_username(name: str, collectible: bool = True) -> bool:
    """Conservative local syntax, not a claim that Telegram will assign a name."""
    if not isinstance(name, str):
        return False
    s = name.removeprefix("@")
    return (4 if collectible else 5) <= len(s) <= 32 and bool(
        re.fullmatch(r"[a-z][a-z0-9_]*[a-z0-9]", s, re.I | re.ASCII)
    ) and "__" not in s


def defaults():
    return dict(min_len=5, max_len=32, colors=[], limit=50, mode="random",
                seed=secrets.randbits(52), words=[], exclude=[], position="any", pos=1,
                mask="", preset="", dictionary="all", allow_letters="", deny_letters="",
                allow_digits="", deny_digits="", min_digits=0, max_digits=32, min_us=0,
                max_us=32, min_unique=1, max_unique=32, first="", last="",
                **dict.fromkeys(TRI, 0))


def apply_preset(key):
    if key not in PRESETS:
        raise ValueError("Unknown preset")
    values = {
        "palindrome": dict(max_len=10), "blocks": dict(min_len=6, max_len=10),
        "mirror": dict(mirror=1, max_len=9), "repeat": dict(repeats=1, max_len=9),
        "letters_seq": dict(digits=-1, underscore=-1, sequence=1, max_len=9),
        "digits_seq": dict(digits=1, sequence=1, min_digits=3, max_len=8),
        "letters": dict(digits=-1, underscore=-1),
        "short": dict(min_len=4, max_len=4),
        "pronounce": dict(digits=-1, underscore=-1, max_len=9),
        "english": dict(mode="dictionary", dictionary="english"),
        "gaming": dict(mode="dictionary", dictionary="gaming"),
        "rare": dict(max_len=7, min_unique=2, max_unique=3),
        "minimal": dict(max_len=6, digits=-1, underscore=-1),
        "clean": dict(deny_letters="lio", deny_digits="10", underscore=-1),
        "black": dict(colors=[15]), "neon": dict(colors=[17]),
        "four": dict(min_len=4, max_len=4, digits=-1, underscore=-1),
        "brand": dict(mode="dictionary", dictionary="brand"),
    }[key]
    return {**defaults(), "preset": key, **values}


def fail(lang, en, ru):
    raise ValueError(ru if lang == "ru" else en)


def parse_mask(mask, lang="en"):
    """Uppercase LDVC and ? are tokens; backslash quotes a literal alphanumeric or _."""
    result = []
    escaped = False
    for ch in mask:
        if not escaped and ch == "\\":
            escaped = True
            continue
        if not escaped and ch in CLASSES:
            result.append(CLASSES[ch])
        elif ch.isascii() and ch.lower() in ALPHABET:
            result.append(ch.lower())
        else:
            fail(lang, "Invalid mask character", "Недопустимый символ в маске")
        escaped = False
    if escaped or (mask and not 4 <= len(result) <= 32):
        fail(lang, "Mask: 4–32 positions, no dangling escape", "В маске нужно 4–32 позиции и завершённое экранирование")
    return result


def normalized(opts, lang="en"):
    if not isinstance(opts, dict):
        fail(lang, "Expected filters", "Нужны параметры поиска")
    o = {**defaults(), **opts}
    if "seed" not in opts:
        o["seed"] = 0

    def check(ok, en, ru):
        if not ok:
            fail(lang, en, ru)

    for k in TRI:
        check(type(o[k]) is int and o[k] in (-1, 0, 1),
              f"Invalid switch: {k}", f"Недопустимое значение: {k}")
    for k, minimum, maximum in (("len",4,32), ("digits",0,32), ("us",0,32), ("unique",1,32)):
        lo, hi = o["min_"+k], o["max_"+k]
        check(type(lo) is int and type(hi) is int and minimum <= lo <= hi <= maximum,
              f"Invalid range: {k} ({minimum}..{maximum})", f"Проверь диапазон {k}: {minimum}–{maximum}")
    for k, lo, hi in (("seed",0,2**64-1), ("pos",1,32), ("limit",1,1000)):
        check(type(o[k]) is int and lo <= o[k] <= hi, f"{k}: {lo}–{hi}", f"{k}: {lo}–{hi}")
    for k, choices in (("mode", MODES), ("position",POSITIONS), ("preset",("",*PRESETS)), ("dictionary", DICTIONARIES)):
        check(isinstance(o[k],str) and o[k] in choices, f"Unknown {k}", f"Неизвестный параметр {k}")
    cs = o["colors"]
    check(isinstance(cs, (tuple,list)) and len(cs)<=3 and all(type(i) is int and 0<=i<=18 for i in cs)
          and len(set(cs)) == len(cs), "Select up to three distinct colors", "Выбери до трёх разных цветов")
    for k in ("allow_letters","deny_letters","allow_digits","deny_digits","first","last"):
        allowed = LETTERS if k.endswith("letters") or k=="first" else DIGITS if k.endswith("digits") else LETTERS+DIGITS
        s = o[k]
        check(isinstance(s,str) and s.isascii() and len(s)<=(1 if k in ("first","last") else 64)
              and all(c in allowed for c in s.lower()), f"Invalid characters: {k}", f"Проверь символы в поле {k}")
        o[k] = "".join(dict.fromkeys(s.lower()))
    for k in ("words", "exclude"):
        words = o[k]
        check(isinstance(words, (list,tuple)) and len(words)<=10 and
              all(isinstance(s, str) and _LITERAL.fullmatch(s) for s in words),
              "Use up to 10 words: A-Z, 0-9, _", "До 10 слов: A–Z, 0–9, _")
        o[k]=list(dict.fromkeys(s.lower() for s in words))
    check(not any(bad in good for bad in o["exclude"] for good in o["words"]),
          "A required word contains a forbidden word", "В обязательном слове есть запрещённое сочетание")
    check(isinstance(o["mask"],str) and len(o["mask"])<=64,
          "Mask is too long", "Маска слишком длинная")
    domains = parse_mask(o["mask"],lang)
    check(o["mode"]!="mask" or domains, "Set a mask first", "Сначала укажи маску")
    if domains:
        check(o["min_len"]<=len(domains)<=o["max_len"],
              "Mask conflicts with length", "Длина маски не попадает в выбранный диапазон")
        o["min_len"]=o["max_len"]=len(domains)
    for switch, kind in (("digits","digits"), ("underscore","us")):
        if o[switch]==1:
            o["min_"+kind]=max(o["min_"+kind],1)
        elif o[switch]==-1:
            o["max_"+kind]=0
    if o["repeat_digits"]==1:
        o["min_digits"]=max(o["min_digits"],2)
    if o["mirror"]==1:
        check(o["repeats"]!=-1, "ABBA requires repeated characters", "Для ABBA нужны повторы")
    check(not (o["repeat_digits"]==1 and o["repeats"]==-1),
          "Repeated digits conflict with no repeats", "Запрещены повторы, но нужны повторяющиеся цифры")
    for kind in ("digits","us","unique"):
        check(o["min_"+kind] <= min(o["max_len"],o["max_"+kind]),
              f"Impossible count: {kind}", f"Условия несовместимы: {kind}")
    check(o["min_digits"]+o["min_us"]<o["max_len"],
          "First character must be a letter", "Для первой буквы не хватает места")
    check(o["min_us"] <= (o["max_len"]-1)//2, "Too many underscores", "Слишком много подчёркиваний")
    check(not (o["alternating"]==1 and (o["min_us"]>0 or o["max_digits"]<o["min_len"]//2
              or o["repeats"]==1 or o["mirror"]==1 or o["repeat_digits"]==1 or o["sequence"]==1)),
          "Alternation conflicts with filters", "Чередование конфликтует с другими фильтрами")
    return o, domains
