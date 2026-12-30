"""Pick the best settings for each simpler method in the container benchmark, without Docker.

    uv run python bench/tune_container.py

Scored by right minus mistakes over all cases, on seeds the benchmark and its rehearsal never use.
"""

import asyncio
import itertools
import json
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from blamebox.containerbench import play, read_plan

FISHER = [{"alpha": a, "correct": c} for a in (0.05, 0.1, 0.2, 0.3, 0.4) for c in (True, False)]
DELTA = [
    {"alpha": a, "controls": c, "repeats": r}
    for a, c, r in itertools.product((0.05, 0.1, 0.2), (2, 3, 4, 5), (1, 2, 3))
]
GRIDS: dict[str, list[dict[str, Any]]] = {
    "leave-one-out + Fisher": FISHER,
    "add-one-in + Fisher": FISHER,
    "delta debugging + recheck": DELTA,
}
SEEDS = range(1000, 1012)


def grades(job: tuple[str, int, int]) -> tuple[tuple[str, int], list[str]]:
    name, option, seed = job
    plan = read_plan(Path("bench/container.toml"))
    plan = replace(plan, methods={name: GRIDS[name][option]})
    with asyncio.Runner() as loop, tempfile.TemporaryDirectory() as folder:
        rows = [
            play(plan, case, seed, Path(folder) / case.folder, loop, real=False)[0][0]
            for case in plan.cases
        ]
    return (name, option), [row["grade"] for row in rows]


def main() -> None:
    jobs = [
        (name, i, seed) for name, grid in GRIDS.items() for i in range(len(grid)) for seed in SEEDS
    ]
    tally: dict[tuple[str, int], Counter[str]] = defaultdict(Counter)
    with ProcessPoolExecutor(6) as pool:
        for key, found in pool.map(grades, jobs, chunksize=8):
            tally[key].update(found)

    def net(key: tuple[str, int]) -> int:
        counts = tally[key]
        return 2 * counts["right"] + counts["undecided"] - counts.total()

    for name, grid in GRIDS.items():
        best = max(range(len(grid)), key=lambda i: net((name, i)))
        counts = tally[name, best]
        print(f"{name:26} {json.dumps(grid[best])}  right {counts['right']} of {counts.total()}")


if __name__ == "__main__":
    main()
