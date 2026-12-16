"""Local deterministic username generator. No network, accounts or user sessions.

A plan is a product of *equivalence classes* of positions: literals, mask
tokens, palindrome/block links and obligatory words prune the space before
search. The cursor addresses generated slots, including rejected candidates.
"""
from bisect import bisect_right
from itertools import accumulate, product
from math import gcd, prod
import random
import re
from time import perf_counter

from colors import color_index, index_from_hash
from dictionaries import LISTS, VOCAB
from validator import (
    ALPHABET, CONS, DIGITS, LETTERS, VOWELS, TRI, PRESETS, DICTIONARIES,
    POSITIONS, MODES, apply_preset, defaults, fail, normalized, parse_mask,
    valid_username,
)

MAX_EXHAUSTIVE = 2_000_000
_BRANCH_CAP = 48
_DOUBLE = re.compile(r"(.)\1")
_DOUBLE_DIGIT = re.compile(r"([0-9])\1")
_DOUBLE_LETTER = re.compile(r"([a-z])\1")
_MIRROR = re.compile(r"(.)(.)\2\1")
_ALT = re.compile(r"(?:[a-z][0-9])+[a-z]?")
_CVC = re.compile(f"(?:[{CONS}][{VOWELS}])+[{CONS}]?")
_VOWEL = re.compile("[aeiou]")
_SEQS = {}
for _alphabet in (LETTERS, DIGITS):
    _SEQS[_alphabet] = re.compile("|".join(
        text[i:i+3] for text in (_alphabet, _alphabet[::-1])
        for i in range(len(text)-2)
    ))
_POW31 = tuple(pow(31, i, 1 << 32) for i in range(32))


def score(name: str) -> int:
    """A memorability heuristic, not a financial valuation."""
    s = name.removeprefix("@").lower()
    if not valid_username(s):
        return 0
    letters = "".join(c for c in s if c in LETTERS)
    digits = sum(c.isdigit() for c in s)
    length = max(0, 40 - 4 * (len(s)-4))
    clean = max(0, 21 - digits * 4 - s.count("_") * 7 - sum(c in "il1o0" for c in s)*2)
    ratio = sum(c in VOWELS for c in letters) / len(letters)
    speech = 15 if _CVC.fullmatch(s) else 11 if .25 <= ratio <= .67 else 3
    structure = 15 if s == s[::-1] or s[:len(s)//2] * 2 == s else (
        9 if _DOUBLE.search(s) or _MIRROR.search(s) or _SEQS[LETTERS].search(s) else 4
    )
    return min(100, length + clean + speech + structure + 18 * (s in VOCAB))


def _starts(n, word, o):
    gap = n - len(word)
    p = o["position"]
    if gap < 0:
        return range(0)
    if p == "any":
        return range(gap+1)
    if p == "inside":
        return range(1, gap)
    if p == "middle":
        return range(gap//2, (gap+1)//2+1)
    j = 0 if p == "start" else gap if p == "end" else o["pos"]-1
    return range(j, j+1) if j <= gap else range(0)


def _first(s, word, o):
    starts = _starts(len(s), word, o)
    if not starts:
        return -1
    return s.find(word, starts.start, starts.stop - 1 + len(word))


def _alphabet(o):
    letters = o["allow_letters"] or LETTERS
    digits = (o["allow_digits"] or DIGITS) if o["max_digits"] else ""
    denied = o["deny_letters"] + o["deny_digits"] + (VOWELS if o["vowels"] == -1 else "")
    return "".join(c for c in letters + digits + ("_" if o["max_us"] else "") if c not in denied)


def _domains(n, o, mask):
    alpha = _alphabet(o)
    result = []
    for i in range(n):
        d = alpha
        if mask:
            d = "".join(c for c in d if c in mask[i])
        if i == 0:
            d = "".join(c for c in d if c in (o["first"] or LETTERS))
        if i == n - 1:
            d = "".join(c for c in d if c in (o["last"] or LETTERS+DIGITS))
        if o["alternating"] == 1:
            d = "".join(c for c in d if c in (DIGITS if i % 2 else LETTERS))
        if o["preset"] == "pronounce":
            d = "".join(c for c in d if c in (VOWELS if i % 2 else CONS))
        if not d:
            return []
        result.append(d)
    return result


def _passes(s, o):
    """Residual predicates; domain and color membership are checked separately."""
    if "__" in s:
        return False
    if o["min_digits"] or o["max_digits"] < len(s):
        if not o["min_digits"] <= sum(c.isdigit() for c in s) <= o["max_digits"]:
            return False
    if not o["min_us"] <= s.count("_") <= o["max_us"]:
        return False
    if o["min_unique"] > 1 or o["max_unique"] < len(s):
        if not o["min_unique"] <= len(set(s)) <= o["max_unique"]:
            return False
    if o["vowels"] and bool(_VOWEL.search(s)) != (o["vowels"] == 1):
        return False
    if o["repeats"] and bool(_DOUBLE.search(s)) != (o["repeats"] == 1):
        return False
    if o["repeat_digits"] and bool(_DOUBLE_DIGIT.search(s)) != (o["repeat_digits"] == 1):
        return False
    if o["mirror"] and bool(_MIRROR.search(s)) != (o["mirror"] == 1):
        return False
    if o["alternating"] and bool(_ALT.fullmatch(s)) != (o["alternating"] == 1):
        return False
    if o["sequence"] and bool(_SEQS[LETTERS].search(s) or _SEQS[DIGITS].search(s)) != (o["sequence"] == 1):
        return False
    preset = o["preset"]
    if preset == "palindrome" and s != s[::-1]:
        return False
    if preset == "blocks" and s != s[:len(s)//2]*2:
        return False
    if preset == "rare" and any(c != s[i%3] for i,c in enumerate(s)):
        return False
    if preset == "letters_seq" and not _SEQS[LETTERS].search(s):
        return False
    if preset == "digits_seq" and not _SEQS[DIGITS].search(s):
        return False
    if preset == "repeat" and not _DOUBLE_LETTER.search(s):
        return False
    for word in o["words"]:
        if _first(s, word, o) < 0:
            return False
    return not any(bad in s for bad in o["exclude"])


def matches(name, opts):
    """Oracle for tests and external tools; does not use the generated plans."""
    if not valid_username(name):
        return False
    s = name.removeprefix("@").lower()
    o, mask = normalized(opts)
    if not o["min_len"] <= len(s) <= o["max_len"]:
        return False
    if o["mode"] == "dictionary" and s not in LISTS[o["dictionary"]]:
        return False
    if o["colors"] and color_index(s) not in o["colors"]:
        return False
    ds = _domains(len(s), o, mask)
    return bool(ds) and all(c in d for c,d in zip(s, ds)) and _passes(s, o)


def _possible(ds, o):
    """Necessary, never sufficient conditions, evaluated on compressed domains."""
    if not ds or any(not d for d in ds):
        return False
    fixed = "".join(d if len(d) == 1 else "." for d in ds)
    if "__" in fixed or any(x in fixed for x in o["exclude"]):
        return False
    if o["repeats"] == -1 and re.search(r"([a-z0-9])\1", fixed):
        return False
    if o["max_digits"] < len(ds) and sum(d.isdigit() for d in ds) > o["max_digits"]:
        return False
    if o["min_digits"] and sum(any(c.isdigit() for c in d) for d in ds) < o["min_digits"]:
        return False
    if sum(d == "_" for d in ds) > o["max_us"] or sum("_" in d for d in ds) < o["min_us"]:
        return False
    if len(set(fixed) - {"."}) > o["max_unique"] or len(set("".join(ds))) < o["min_unique"]:
        return False
    if o["vowels"] == 1 and not _VOWEL.search("".join(ds)):
        return False
    return "." in fixed or _passes(fixed, o)


class _Plan:
    """Factorized linear hash. Correct for overflow: work in Z/2³²Z, *then* floorMod 19."""
    __slots__ = ("base", "fixed", "variables", "size", "anchors", "witness", "offset", "step")

    def __init__(self, ds, labels, anchors, witness, rng):
        n = len(ds)
        fixed = 0
        base = [""] * n
        variables = []
        for label in dict.fromkeys(labels):
            positions = [i for i,x in enumerate(labels) if x == label]
            domain = ds[positions[0]]
            weight = sum(_POW31[n-i-1] for i in positions) & 0xFFFFFFFF
            if len(domain) == 1:
                fixed += ord(domain) * weight
                for i in positions:
                    base[i] = domain
            else:
                variables.append((positions, domain, weight))
        self.base, self.fixed = base, fixed
        self.variables = variables[::-1]
        self.size = prod(len(d) for _,d,_ in variables)
        self.anchors = anchors
        self.witness = witness
        self.offset = 0
        self.step = 1
        if rng and self.size > 1:
            self.offset = rng.randrange(self.size)
            self.step = rng.randrange(1, self.size)
            while gcd(self.step, self.size) != 1:
                self.step = self.step % (self.size-1) + 1

    def get(self, k, o):
        if self.step != 1 or self.offset:
            k = (k*self.step + self.offset) % self.size
        chars = self.base.copy()
        h = self.fixed
        for places, domain, weight in self.variables:
            k, idx = divmod(k, len(domain))
            c = domain[idx]
            h += ord(c) * weight
            for i in places:
                chars[i] = c
        if o["colors"] and index_from_hash(h) not in o["colors"]:
            return None
        return self._accept(chars, o)

    def walk(self, start, o):
        """Join prefix hashes to one precomputed suffix lookup table.

        For consecutive slots only the last free variable changes. Reject
        off-color slots before building the string, but still yield a slot for
        progress, deadlines and stable continuation. Never allocate a full
        Cartesian product; the table below is at most 37 entries.
        """
        if not self.variables:
            yield self.get(0, o)
            return
        places, domain, weight = self.variables[0]
        tail = tuple((c, weight * ord(c)) for c in domain)
        prefix = self.variables[1:]
        colors = o["colors"]
        first, skip = divmod(start, len(tail))
        chars = self.base.copy()
        for rank in range(first, self.size // len(tail)):
            h = self.fixed
            for idxs, choices, multiplier in prefix:
                rank, j = divmod(rank, len(choices))
                c = choices[j]
                h += ord(c) * multiplier
                for i in idxs:
                    chars[i] = c
            for c, delta in tail[skip:]:
                if colors and index_from_hash(h + delta) not in colors:
                    yield None
                    continue
                for i in places:
                    chars[i] = c
                yield self._accept(chars, o)
            skip = 0

    def _accept(self, chars, o):
        s = "".join(chars)
        # One canonical location per required substring and witness. No unbounded set.
        for word, j in self.anchors:
            if _first(s,word,o) != j:
                return None
        if self.witness:
            rx, j = self.witness
            hit = rx.search(s)
            if hit is None or hit.start() != j:
                return None
        return s if _passes(s, o) else None


def _plans(ds, o, rng):
    n = len(ds)
    if not _possible(ds, o):
        return
    if o["preset"] == "blocks" and n % 2:
        return
    labels = list(range(n))
    if o["preset"] == "blocks":
        labels = [i % (n//2) for i in labels]
    elif o["preset"] == "palindrome":
        labels = [min(i, n-1-i) for i in labels]
    elif o["preset"] == "rare":
        labels = [i % 3 for i in labels]

    # Branch on the rarest/largest mandatory terms. When the placement
    # product grows too large the remaining predicates run as post-filters.
    splits = []
    branches = 1
    for word in sorted(o["words"], key=len, reverse=True):
        placements = [(word, j) for j in _starts(n, word, o)
                      if all(c in ds[j+k] for k,c in enumerate(word))]
        if not placements:
            return
        if branches * len(placements) <= _BRANCH_CAP:
            splits.append(placements)
            branches *= len(placements)

    witnesses = [None]
    if o["mirror"] == 1 and (n-3) * branches <= _BRANCH_CAP:
        witnesses = [(_MIRROR,j) for j in range(n-3)]
    elif o["repeat_digits"] == 1 and (n-2) * branches <= _BRANCH_CAP:
        witnesses = [(_DOUBLE_DIGIT,j) for j in range(1,n-1)]
    elif o["repeats"] == 1 and (n-1) * branches <= _BRANCH_CAP:
        rx = _DOUBLE_LETTER if o["preset"] == "repeat" else _DOUBLE
        witnesses = [(rx,j) for j in range(n-1)]

    for anchors in product(*splits):
        base = ds.copy()
        for word, j in anchors:
            if not all(c in base[j+k] for k,c in enumerate(word)):
                break
            base[j:j+len(word)] = word
        else:
            for witness in witnesses:
                domains = base.copy()
                ids = labels.copy()
                if witness:
                    rx, j = witness
                    if rx in (_DOUBLE_LETTER,_DOUBLE_DIGIT):
                        alphabet = LETTERS if rx is _DOUBLE_LETTER else DIGITS
                        domains[j] = "".join(c for c in domains[j] if c in alphabet)
                    links = [(j,j+3), (j+1,j+2)] if rx is _MIRROR else [(j,j+1)]
                    for a,b in links:
                        ids = [ids[a] if x == ids[b] else x for x in ids]
                common = {}
                for i, label in enumerate(ids):
                    d = domains[i]
                    if label not in common:
                        common[label] = d
                    elif d != common[label]:
                        common[label] = "".join(c for c in common[label] if c in d)
                domains = [common[label] for label in ids]
                if len(common) >= o["min_unique"] and _possible(domains, o):
                    yield _Plan(domains, ids, anchors, witness, rng)


def _prepare(filters, lang):
    o, mask = normalized(filters, lang)
    rng = random.Random(o["seed"]) if o["mode"] == "random" else None
    if o["mode"] == "dictionary":
        return o, mask, [], len(LISTS[o["dictionary"]])
    plans = []
    for n in range(o["min_len"], o["max_len"]+1):
        ds = _domains(n, o, mask)
        plans.extend(_plans(ds, o, rng))
    if not plans:
        fail(lang, "No valid layout. Check length, required words, mask and character filters.",
             "Нет подходящей раскладки. Проверь длину, положение слов, маску и ограничения символов.")
    total = sum(p.size for p in plans)
    if o["mode"] == "exhaustive" and total > MAX_EXHAUSTIVE:
        fail(lang, "Exhaustive search: at most 2M candidates. Narrow the mask or use sequential mode.",
             "Для полного перебора нужно до 2 млн вариантов. Сузь маску или выбери поиск по порядку.")
    if rng:
        rng.shuffle(plans)
    return o, mask, plans, total


def validate(opts, lang="en"):
    """Return normalized filters or a localized explanation for a contradiction."""
    return _prepare(opts, lang)[0]


def _random_slots(plans, cursor):
    """Round-robin by plan, affine permutation within each; no bias to length 32.

    Skip directly to the desired round with binary search instead of replaying
    past rounds; cursor space can be larger than 2**64.
    """
    if cursor:
        lo, hi = 0, max(p.size for p in plans)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if sum(min(mid, p.size) for p in plans) <= cursor:
                lo = mid
            else:
                hi = mid-1
        cursor -= sum(min(lo, p.size) for p in plans)
        k = lo
    else:
        k = 0
    active = [p for p in plans if p.size > k]
    while active:
        for i in range(cursor,len(active)):
            yield active[i], k
        cursor = 0
        k += 1
        active = [p for p in active if p.size > k]


def _sequential(plans, cursor, o):
    ends = list(accumulate(p.size for p in plans))
    idx = bisect_right(ends, cursor)
    for i in range(idx, len(plans)):
        p = plans[i]
        start = cursor - (ends[i-1] if i else 0) if i == idx else 0
        yield from p.walk(start, o)


def _candidates(o, mask, plans, cursor):
    if o["mode"] == "dictionary":
        domains = {n: _domains(n, o, mask) for n in range(o["min_len"], o["max_len"]+1)}
        for s in LISTS[o["dictionary"]][cursor:]:
            ds = domains.get(len(s))
            if (ds and all(c in d for c,d in zip(s, ds)) and _passes(s,o)
                    and (not o["colors"] or color_index(s) in o["colors"])):
                yield s
            else:
                yield None
        return
    if o["mode"] == "random":
        for plan, k in _random_slots(plans, cursor):
            yield plan.get(k, o)
    else:
        yield from _sequential(plans, cursor, o)


def search(opts, cursor=0, timeout=5.0, cancel=None, progress=None, limit=None):
    """Search one page. Cursor is the first unvisited ordinal for these exact filters.

    checked is per-call; cursor and total are cumulative. A target count over
    the page cap requires repeated calls, even in bounded exhaustive mode.
    """
    start = perf_counter()
    if limit is not None:
        opts = dict(opts, limit=limit)
    o, mask, plans, total = _prepare(opts, "en")
    if cursor is None:
        cursor = 0
    if type(cursor) is not int or not 0 <= cursor <= total:
        raise ValueError("Invalid cursor")
    names = []
    checked = 0
    last = start
    budget = min(60.0, max(0.0, float(timeout)))

    def snapshot(status):
        return dict(status=status, names=names.copy(), found=len(names), total=total,
                    checked=checked, cursor=cursor+checked, elapsed=perf_counter()-start)

    for s in _candidates(o, mask, plans, cursor):
        if checked % 128 == 0:
            if cancel and cancel():
                return snapshot("cancelled")
            now = perf_counter()
            if now - start >= budget:
                return snapshot("timeout")
            if progress and now - last >= 1.2:
                progress(snapshot("running"))
                last = now
        checked += 1
        if s is not None:
            names.append(s)
            if len(names) >= o["limit"] and cursor + checked < total:
                return snapshot("limit")
    return snapshot("done")
