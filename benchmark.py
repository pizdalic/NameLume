"""Reproducible, offline NameLume performance checks."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import os
import platform
from statistics import median
from time import perf_counter

import engine


def settings(**overrides):
    options = engine.defaults()
    options.update(seed=614901, **overrides)
    return options


def measure(job):
    opts, timeout = job
    result = engine.search(opts, timeout=timeout)
    return {k:result[k] for k in ("checked","found","elapsed","total","status")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    args = parser.parse_args()
    trials = max(3, min(25, args.trials))
    cases = {
        "snowy_7_black_exhaustive":settings(min_len=7,max_len=7,mode="exhaustive",
                                           words=["snowy"],colors=[15],digits=-1,underscore=-1,limit=500),
        "mask_llldd_three_colors":settings(min_len=5,max_len=5,mode="mask",
                                            mask="LLLDD",colors=[1,15,17],limit=500),
        "default_random_50":settings(),
    }
    output = {"python":platform.python_version(),"machine":platform.machine(),
              "visible_cpus":os.cpu_count(),"trials":trials,"cases":{}}
    for key,opts in cases.items():
        measure((opts,3))
        samples=[measure((opts,3)) for _ in range(trials)]
        output["cases"][key] = {
            "checked":samples[0]["checked"],"found":samples[0]["found"],"status":samples[0]["status"],
            "median_ms":round(1000*median(x["elapsed"] for x in samples),2),
            "median_slots_per_sec":round(median(x["checked"]/x["elapsed"] for x in samples)),
        }
    jobs = [(settings(mode="mask",mask="LLLLL",min_len=5,max_len=5,colors=[i],limit=500),3)
            for i in range(8)]
    start=perf_counter()
    with ProcessPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(measure,jobs))
    output["parallel_2_workers"]={
        "jobs":len(results),"checked":sum(x["checked"] for x in results),
        "found":sum(x["found"] for x in results),"wall_ms":round((perf_counter()-start)*1000,1)}
    print(json.dumps(output,indent=2))


if __name__=="__main__":
    main()
