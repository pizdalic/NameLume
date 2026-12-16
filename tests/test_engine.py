"""Offline search tests: differential comparisons, resumability, no API calls."""
from itertools import product

import pytest

import engine as e
from colors import color_index


def test_snowy_black_reference_set():
    q = dict(min_len=7, max_len=7, colors=[15], words=["SnOwY"],
             digits=-1, underscore=-1, mode="exhaustive", limit=500)
    r = e.search(q)
    expected = {a + "snowy" + b for gap in (0,1,2)
                for pair in product("abcdefghijklmnopqrstuvwxyz", repeat=2)
                for a,b in [("".join(pair[:gap]), "".join(pair[gap:]))]
                if color_index(a + "snowy" + b) == 15}
    assert r["checked"] == r["total"] == 3*26*26
    assert len(expected) == len(r["names"]) == r["found"] == 106
    assert expected == set(r["names"])
    assert "ysnowyv" in expected
    assert not {"snowyxx", "absnowy"} & expected


@pytest.mark.parametrize("index", range(19))
def test_planned_hash_matches_reference(index):
    prefix = "z" * 30
    q = dict(mask=prefix + "LL", colors=[index], limit=500, mode="mask")
    expected = [prefix+a+b for a,b in product(e.LETTERS, repeat=2)
                if color_index(prefix+a+b) == index]
    assert e.search(q)["names"] == expected


@pytest.mark.parametrize("name,ok", [
    ("@A102", True), ("a_3_a", True), ("a"*32, True), ("a"*33, False),
    ("abc", False), ("a__bc", False), ("1first", False), ("абвг", False),
    ("_abc", False), ("end_", False), ("@abc!", False), ("@@abcdef", False),
    ("aKgh", False),
])
def test_syntax(name, ok):
    assert e.valid_username(name) == ok
    if ok:
        assert e.valid_username(name, collectible=False) == (len(name.strip("@")) >= 5)


@pytest.mark.parametrize("position,yes,no", [
    ("any", "foxabc", "xfoxx".replace("f","b")),
    ("start", "foxabc", "afoxbc"), ("end", "abcfox", "afoxbc"),
    ("inside", "afoxbc", "abcfox"), ("middle", "abfoxc", "foxabc"),
    ("middle", "afoxbc", "abcfox"), ("at", "afoxbc", "abfoxc"),
])
def test_positions(position, yes, no):
    f = dict(min_len=4, max_len=6, words=["Fox"], position=position, pos=2)
    assert e.matches(yes, f) and not e.matches(no, f)
    assert all(e.matches(x, f) for x in e.search(f)["names"])


@pytest.mark.parametrize("k,yes,no", [
    ("digits", "abc12", "qwert"), ("underscore","s_ky","user"),
    ("repeats","appal","arena"), ("vowels","tiger","qrst"),
    ("sequence","z321a","z319a"), ("sequence","cba24","cad24"),
    ("repeat_digits","a113", "a123"), ("mirror","cabba","acbbt"),
    ("alternating","a1b2c","ab1c2"),
])
def test_tristates(k,yes,no):
    for switch in (-1,0,1):
        f = {k:switch,"min_len":4,"max_len":6}
        assert e.matches(yes, f) == (switch != -1)
        assert e.matches(no, f) == (switch != 1)


def test_counts_literal_and_allowlists():
    q = dict(mask="LD_?L", allow_letters="abX", deny_letters="x",
             allow_digits="13", deny_digits="3", first="a", last="b",
             min_digits=1, max_digits=1, min_unique=4, max_unique=4,
             min_us=1, max_us=1, exclude=["ab"], mode="mask")
    assert e.search(q)["names"] == ["a1_bb"]
    assert e.search({"mask":r"\L\D\C\V\L"})["names"] == ["ldcvl"]
    for s in e.search({"mask":"CVCVC","limit":10})["names"]:
        assert all(c in (e.VOWELS if i%2 else e.CONS) for i,c in enumerate(s))


@pytest.mark.parametrize("q", [
    {"min_len":3}, {"max_len":33}, {"mask":"DDDD","min_len":4}, {"mask":"LLLL\\"},
    {"mask":"ll__l"}, {"colors":[1,1]}, {"colors":[0,1,2,3]}, {"colors":[19]},
    {"position":"at","pos":0}, {"digits":-1,"repeat_digits":1},
    {"words":["abc"],"exclude":["bc"]}, {"first":"5"}, {"last":"_"},
    {"allow_letters":"xyz","vowels":1}, {"underscore":-1,"min_us":1},
    {"alternating":1,"mirror":1}, {"min_unique":4,"max_unique":3},
    {"mask":"LLLLL","min_digits":2}, {"mode":"exhaustive"},
    {"mask":"CD1_?"+"_"*70}, {"words":["hello"],"digits":2},
    {"words":["snowy"],"mask":"?LDDC"}, {"words":["abc","xyz"],"position":"start"},
    {"mode":"mask"}, {"words":["z"*33]}, {"limit":-1}, {"allow_letters":"ю"},
])
def test_contradictions(q):
    with pytest.raises(ValueError):
        e.validate(q, "ru")


@pytest.mark.parametrize("mode", ["random","sequential","exhaustive","mask"])
@pytest.mark.parametrize("extra", [
    {"words":["aa"]}, {"words":["ab","ba"]}, {"words":["a"],"mirror":1},
    {"repeats":1}, {"repeats":-1}, {"repeat_digits":1},
    {"preset":"palindrome"}, {"preset":"blocks"}, {"preset":"rare"},
    {"words":["a"],"exclude":["aaa"],"position":"inside","max_digits":1},
])
def test_no_missing_or_duplicate_names_after_resume(mode,extra):
    f = dict(min_len=4,max_len=4,allow_letters="ab",allow_digits="1",
             limit=5,mode=mode,seed=117,mask="????",**extra)
    expect = {"".join(t) for t in product("ab1_", repeat=4) if e.matches("".join(t), f)}
    seen = []
    cursor = 0
    while True:
        r = e.search(f, cursor=cursor)
        assert r["cursor"] == cursor+r["checked"]
        seen.extend(r["names"])
        cursor = r["cursor"]
        if r["status"] == "done":
            assert cursor == r["total"]
            break
        assert r["status"] == "limit" and r["checked"] > 0
    assert seen == e.search(f,limit=500)["names"]
    assert set(seen) == expect and len(seen) == len(expect)


@pytest.mark.parametrize("preset", e.PRESETS)
def test_presets(preset):
    f = {**e.apply_preset(preset), "seed":12345, "limit":8}
    r = e.search(f)
    assert len(r["names"]) == 8
    for s in r["names"]:
        assert e.matches(s, f)
        assert 0 <= e.score(s) <= 100


@pytest.mark.parametrize("key", e.DICTIONARIES)
def test_dictionary(key):
    f = dict(mode="dictionary",dictionary=key,limit=500)
    r = e.search(f)
    assert r["names"] and set(r["names"]) <= set(e.LISTS[key])
    assert all(e.matches(x, f) for x in r["names"])


def test_cancellation_deadline_and_progress(monkeypatch):
    f = dict(seed=123, limit=500, mode="sequential", min_len=7, max_len=7)
    assert e.search(f, cancel=lambda: True)["checked"] == 0
    a = e.search(f, timeout=0)
    assert a["status"] == "timeout" and not a["checked"]
    events = []
    t = iter([0, .1, 1.3, 1.4, 1.5])
    monkeypatch.setattr(e,"perf_counter",lambda:next(t))
    r = e.search(f, cancel=lambda: bool(events), progress=events.append)
    assert events[0]["status"] == "running" and events[0]["checked"] == 128
    assert r["status"] == "cancelled" and r["checked"] == r["cursor"] == 256
    assert len(events[0]["names"]) == 128


def test_wide_cursor_has_no_int64_bound():
    f = dict(min_len=32, max_len=32, mode="random", seed=5)
    first = e.search(f,cursor=2**91,limit=20)
    next_page = e.search(f,cursor=first["cursor"],limit=20)
    assert e.search(f,cursor=2**91,limit=40)["names"] == first["names"]+next_page["names"]
