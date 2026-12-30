"""Pick the best settings for each simpler method, on development seeds only.

    uv run python bench/tune.py                # all of them, 6 minutes on a busy machine
    uv run python bench/tune.py "our maths"    # only those with this in their name

Every method is tuned twice at each budget, over all supported cases together. Once for right
verdicts minus wrong ones, which makes most of them guess. And once, called "careful", for right
verdicts among the settings that are wrong in at most 5% of the cases. That is the comparison with
Blamebox at the same standard. If no setting is that careful, the one with the fewest mistakes is
taken.
"""

import itertools
import json
import sys
from collections import defaultdict
from dataclasses import replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from blamebox.engine import decide, infer
from blamebox.methods import fixed_settings, make
from blamebox.simbench import MISTAKES, UNFINISHED, Plan, cap, grade, load, one_thread_each
from blamebox.worlds import Case, build

FIXED = [
    {"alpha": a, "correct": c}
    for a in (0.001, 0.003, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4)
    for c in (False, True)
]
DELTA = [
    {"alpha": a, "controls": c, "repeats": r}
    for a, c, r in itertools.product(
        (0.001, 0.003, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3), (1, 3, 5, 8, 12), (1, 2, 4, 6, 9)
    )
]
MATHS = [
    {"sure": p, "evidence_over_chance": e, "sure_nothing": n}
    for p, e, n in itertools.product(
        (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.97),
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
CAREFUL = 0.05
"""Share of all cases that a careful setting may get wrong."""

Key = tuple[str, int, int]


def play(job: tuple[Case, int], plan: Plan, names: list[str]) -> list[tuple[Key, str]]:
    case, seed = job
    out = []
    for name in names:
        grid = GRIDS[name]
        for rounds in plan.rounds:
            if grid is MATHS:
                # The design and the scoring do not depend on the thresholds: do them once.
                world = build(case, seed, cap(case, rounds))
                make(name, {})(world, seed)
                settings = fixed_settings(world, seed, {})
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
    names = [name for name in GRIDS if not sys.argv[1:] or sys.argv[1] in name]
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
        for results in pool.imap_unordered(partial(play, plan=plan, names=names), jobs, 4):
            for key, result in results:
                tally[key][result] += 1
    saved = Path("bench/results/tuning.json")
    best: dict[str, Any] = json.loads(saved.read_text())
    for name in names:
        grid = GRIDS[name]
        for rounds in plan.rounds:
            n = sum(tally[name, rounds, 0].values())
            found: list[dict[str, Any]] = [
                {
                    "options": options,
                    "right": tally[name, rounds, i]["right"] / n,
                    "wrong": sum(tally[name, rounds, i][g] for g in MISTAKES) / n,
                }
                for i, options in enumerate(grid)
            ]
            careful = [f for f in found if f["wrong"] <= CAREFUL]
            careful = careful or [min(found, key=lambda f: f["wrong"])]
            best[f"{name} @ {rounds}"] = max(found, key=lambda f: f["right"] - f["wrong"])
            best[f"{name}, careful @ {rounds}"] = max(careful, key=lambda f: f["right"])
            for title in (f"{name} @ {rounds}", f"{name}, careful @ {rounds}"):
                print(title, json.dumps(best[title]), flush=True)
    saved.write_text(json.dumps(best, indent=1) + "\n")


if __name__ == "__main__":
    main()
