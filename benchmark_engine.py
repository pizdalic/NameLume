"""Reproducible, offline benchmark of local generation. No Telegram requests."""
import json
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter

from engine import matches, search


CASES = {
    "snowy-black": dict(min_len=7,max_len=7,mode="exhaustive",words=["snowy"],
                        digits=-1,underscore=-1,colors=[15],limit=500),
    "black-4-letters-1-or-2-unique": dict(min_len=4,max_len=4,mode="exhaustive",
                        mask="LLLL",colors=[15],max_unique=2,limit=500),
    "random-black-8": dict(seed=2026,min_len=8,max_len=8,mode="random",
                        colors=[15],limit=500),
}


def one(key):
    opts = CASES[key]
    r = search(opts, timeout=30)
    assert r["status"] in ("done", "limit")
    assert len(set(r["names"])) == r["found"]
    assert all(matches(s, opts) for s in r["names"])
    return {k:r[k] for k in ("elapsed","checked","found","status")}


def benchmark():
    print(platform.python_implementation(),platform.python_version(),platform.machine())
    for key in CASES:
        results = [one(key) for _ in range(5)]
        seconds = median(x["elapsed"] for x in results)
        r = results[0]
        print(f'{key}: median of 5 = {seconds:.6f}s, {r["checked"]:,} checked, '
              f'{r["found"]} found, {r["checked"]/seconds:,.0f} checks/s ({r["status"]})')
    key = "black-4-letters-1-or-2-unique"
    before = perf_counter()
    children = [subprocess.Popen([sys.executable, "-B", __file__, "--case", key],
                                 stdout=subprocess.PIPE, text=True) for _ in range(2)]
    checked = 0
    for p in children:
        output = p.communicate(timeout=45)[0]
        assert p.returncode == 0
        checked += json.loads(output)["checked"]
    dt = perf_counter()-before
    print(f'2 processes incl. startup & verification: {dt:.3f}s, '
          f'{checked:,} total slots, {checked/dt:,.0f} checks/s combined')


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--case":
        print(json.dumps(one(sys.argv[2])))
    else:
        benchmark()
