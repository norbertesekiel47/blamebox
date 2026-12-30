"""What is in the wrong names that the check confirmed?

    uv run python bench/confirmed_wrong.py

Run it after the simulated benchmark, in the same folder. It takes every wrong name that got the
headline "It was" at the largest budget, plays that world again, and looks at the true pass rates.
Does undoing what was named make the bad config better? Does it bring it all the way back to good?
"""

import json
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import numpy as np

from blamebox.containerbench import save
from blamebox.methods import make
from blamebox.simbench import cap, load, one_thread_each, provenance
from blamebox.worlds import build

PLAN = Path("bench/simulated.toml")
RESULTS = Path("bench/results")
CLOSE = 0.02
"""Pass rates this near to each other count as the same."""


def look(job: tuple[str, int]) -> dict[str, Any]:
    name, seed = job
    plan = load(PLAN)
    case = next(c for c in plan.cases if c.name == name)
    world = build(case, seed, cap(case, max(plan.rounds)))
    found = make("blamebox", plan.options("blamebox", 0))(world, seed).explanation
    assert found is not None
    rate = (1 / (1 + np.exp(-world.logit))).mean(1)
    named, bad = sum(1 << c for c in found.changes), 2**world.changes - 1
    return {
        "case": name,
        "seed": seed,
        "named": found.describe([f"{c + 1}" for c in range(world.changes)]),
        "undoing_it_helps": bool(rate[bad & ~named] > rate[bad] + CLOSE),
        "undoing_it_repairs_all": bool(rate[bad & ~named] >= rate[0] - CLOSE),
    }


def main() -> None:
    one_thread_each()
    source = provenance("bench.confirmed_wrong", PLAN)
    source["command"] = "uv run python bench/confirmed_wrong.py"
    lines = (RESULTS / "simulated.worlds.jsonl").read_text().splitlines()
    largest = max(load(PLAN).rounds)
    jobs = [
        (r["case"], r["seed"])
        for r in map(json.loads, lines)
        if (r["method"], r["rounds"], r["check"]) == ("blamebox", largest, "It was")
        and r["grade"] != "right"
    ]
    with get_context("spawn").Pool(4) as pool:
        rows = pool.map(look, jobs)
    totals = {k: sum(r[k] for r in rows) for k in ("undoing_it_helps", "undoing_it_repairs_all")}
    save(RESULTS / "confirmed_wrong.json", {**source, "names": len(rows), **totals, "rows": rows})
    print(len(rows), totals)


if __name__ == "__main__":
    main()
