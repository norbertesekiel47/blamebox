"""Pick the best settings for each simpler method, on development seeds only.

    uv run python bench/tune.py

Every method is tuned for the headline metric itself, separately at each budget: right verdicts
minus wrong ones, over all supported cases. Tuning for right verdicts alone would only teach
them to guess.
"""

import itertools
import json
from collections import defaultdict
from dataclasses import replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from blamebox.engine import decide, infer
from blamebox.methods import make, settings_for
from blamebox.simbench import UNFINISHED, Plan, cap, grade, load, net, one_thread_each
from blamebox.worlds import Case, build

FIXED = [
    {"alpha": a, "correct": c} for a in (0.01, 0.05, 0.1, 0.2, 0.3, 0.4) for c in (False, True)
]
DELTA = [
    {"alpha": a, "controls": c, "repeats": r}
    for a, c, r in itertools.product(
        (0.01, 0.02, 0.05, 0.1, 0.2, 0.3), (1, 3, 5, 8, 12), (1, 2, 4, 6, 9)
    )
]
MATHS = [
    {"sure": p, "evidence_over_chance": e, "sure_nothing": n}
    for p, e, n in itertools.product(
        (0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 0.95),
        (1.0, 5.0, 20.0),
        (0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7, 0.9),
    )
]
GRIDS: dict[str, list[dict[str, Any]]] = {
    "leave-one-out + Fisher": FIXED,
    "add-one-in + Fisher": FIXED,
    "delta debugging": DELTA,
    "delta debugging + recheck": DELTA,
    "leave-one-out + our maths": MATHS,
    "add-one-in + our maths": MATHS,
    "random mixes + our maths": MATHS,
}
WORLDS = 40

Key = tuple[str, int, int]


def play(job: tuple[Case, int], plan: Plan) -> list[tuple[Key, str]]:
    case, seed = job
    out = []
    for name, grid in GRIDS.items():
        for rounds in plan.rounds:
            if grid is MATHS:
                # The design and the scoring do not depend on the thresholds: do them once.
                world = build(case, seed, cap(case, rounds))
                make(name, {})(world, seed)
                settings = settings_for(world, seed)
                belief = infer(world.history, settings)
            for index, options in enumerate(grid):
                if grid is MATHS:
                    verdict = decide(world.history, belief, replace(settings, **options))
                else:
                    world = build(case, seed, cap(case, rounds))
                    verdict = make(name, options)(world, seed)
                result = grade(verdict or UNFINISHED, world.truth)
                out.append(((name, rounds, index), result))
    return out


def main() -> None:
    one_thread_each()
    plan = load(Path("bench/simulated.toml"), "development")
    plan = replace(plan, worlds=WORLDS)
    jobs = [
        (case, plan.first_seed + i)
        for i in range(plan.worlds)
        for case in plan.cases
        if case.name in plan.supported
    ]
    tally: dict[Key, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    with get_context("spawn").Pool(8) as pool:
        for results in pool.imap_unordered(partial(play, plan=plan), jobs, chunksize=4):
            for key, result in results:
                tally[key][result] += 1
    best = {}
    for name, grid in GRIDS.items():
        for rounds in plan.rounds:
            nets = [
                sum(net(g) * n for g, n in tally[name, rounds, i].items()) for i in range(len(grid))
            ]
            ranked = sorted(range(len(grid)), key=lambda i: -nets[i])
            top = ranked[0]
            n = sum(tally[name, rounds, top].values())
            best[f"{name} @ {rounds}"] = {
                "options": grid[top],
                "right": tally[name, rounds, top]["right"] / n,
                "net": nets[top] / n,
                "net_of_worst_option": nets[ranked[-1]] / n,
            }
            print(name, f"{rounds}x", json.dumps(best[f"{name} @ {rounds}"]))
    Path("bench/results").mkdir(exist_ok=True)
    Path("bench/results/tuning.json").write_text(json.dumps(best, indent=1) + "\n")


if __name__ == "__main__":
    main()
