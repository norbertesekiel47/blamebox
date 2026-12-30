"""The container benchmark: methods against planted culprits, with every trial run in Docker.

    uv run python -m blamebox.containerbench bench/container.toml --out runs/container

Each case plants its culprit by telling a scripted agent what breaks it. No model is called, so it
needs no API key. All methods read from one log per case: when two of them ask for the same
config, task and repeat number they get the same trial, which is fair and saves containers.
"""

import argparse
import asyncio
import json
import os
import shlex
import sys
import time
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from blamebox.config import Change, Config, Mix, compare, load, mix
from blamebox.engine import Verdict
from blamebox.explanations import NO_REGRESSION, Explanation, Kind
from blamebox.harbor_trials import executor, remove_leftovers
from blamebox.methods import make
from blamebox.runner import Budget, Execute, Launch, Log, Outcome, Runner, Task, find_tasks, run_tag
from blamebox.scripted import predict
from blamebox.simbench import grade, provenance
from blamebox.worlds import OutOfBudget, World


@dataclass(frozen=True)
class Plant:
    name: str
    weakness: dict[str, Any]
    truth: Explanation

    @property
    def folder(self) -> str:
        return self.name.replace(",", "").replace(" ", "-")


@dataclass(frozen=True)
class Plan:
    good: Config
    bad: Config
    changes: tuple[Change, ...]
    tasks: tuple[Task, ...]
    max_trials: int
    seed: int
    rehearse_from: int
    methods: dict[str, dict[str, Any]]
    cases: tuple[Plant, ...]

    def mix(self, case: Plant, seed: int, config: int) -> Mix:
        built = mix(self.good, self.bad, self.changes, config)
        return replace(built, settings={**built.settings, "weakness": case.weakness, "seed": seed})


def read_plan(path: Path) -> Plan:
    raw = tomllib.loads(path.read_text())
    good, bad = load(Path(raw["good"])), load(Path(raw["bad"]))
    changes = compare(good, bad)
    labels = [c.label for c in changes]
    cases = []
    for case in raw["case"]:
        guilty = tuple(sorted(labels.index(label) for label in case["culprit"]))
        truth = Explanation(Kind(case["kind"]), guilty) if guilty else NO_REGRESSION
        cases.append(Plant(case["name"], case.get("weakness", {}), truth))
    tasks = tuple(t for t in find_tasks(Path(raw["tasks"])) if t.name in raw["use_tasks"])
    return Plan(
        good=good,
        bad=bad,
        changes=changes,
        tasks=tasks,
        max_trials=raw["max_trials"],
        seed=raw["seed"],
        rehearse_from=raw["rehearse_from"],
        methods=raw["method"],
        cases=tuple(cases),
    )


@dataclass(kw_only=True)
class ContainerWorld(World):
    """Real trials behind the interface the methods know from the simulation."""

    runner: Runner
    loop: asyncio.Runner
    crash_is_failure: bool
    """The simpler methods have no idea of a crash, and would learn nothing from one."""
    parallel: int = 4

    def run_all(self, cells: Sequence[tuple[int, int]]) -> None:
        for start in range(0, len(cells), self.parallel):
            chunk = cells[start : start + self.parallel]
            for trial in self.loop.run(self.runner.batch("search", chunk)):
                failed = trial.passed is None and self.crash_is_failure
                self.record(replace(trial, passed=False) if failed else trial)
            if self.runner.stopped:
                raise OutOfBudget


def play(
    plan: Plan, case: Plant, seed: int, folder: Path, loop: asyncio.Runner, real: bool
) -> tuple[list[dict[str, Any]], Log]:
    """Every method on one case. Later methods reuse the trials of earlier ones."""

    def mix_for(config: int) -> Mix:
        return plan.mix(case, seed, config)

    log = Log(folder / "results.jsonl")
    remove_leftovers(log.lost())
    execute = executor(mix_for, plan.tasks, folder) if real else pretend(mix_for)
    rows = []
    for name, options in plan.methods.items():
        runner = Runner(
            log=log,
            tasks=plan.tasks,
            fingerprint=lambda config: mix_for(config).fingerprint(),
            execute=execute,
            budget=Budget(plan.max_trials, float("inf"), 0.02),
            tag=run_tag(folder),
        )
        world = ContainerWorld(
            changes=len(plan.changes),
            tasks=len(plan.tasks),
            max_trials=plan.max_trials,
            runner=runner,
            loop=loop,
            crash_is_failure=name != "blamebox",
        )
        verdict: Verdict = make(name, options)(world, seed)
        labels = [c.label for c in plan.changes]
        rows.append(
            {
                "case": case.name,
                "method": name,
                "grade": grade(verdict, case.truth),
                "answer": verdict.explanation.describe(labels)
                if verdict.explanation
                else f"can't tell: {verdict.reason}",
                "trials": len(world.history),
                "dollars": round(sum(t.cost for t in world.history), 2),
            }
        )
    log.close()
    return rows, log


def pretend(mix_for: Callable[[int], Mix]) -> Execute:
    """The scripted agent without Docker. For choosing budgets and for tests."""

    async def execute(launch: Launch) -> Outcome:
        return Outcome(predict(mix_for(launch.config), launch.cell), 0.02)

    return execute


def play_without_docker(job: tuple[Path, int]) -> list[dict[str, Any]]:
    path, seed = job
    plan, rows = read_plan(path), []
    with asyncio.Runner() as loop, TemporaryDirectory() as folder:
        for case in plan.cases:
            rows += play(plan, case, seed, Path(folder) / case.folder, loop, real=False)[0]
    return rows


def rehearse(path: Path, seeds: int) -> list[dict[str, Any]]:
    """The same benchmark without containers, on many seeds the real one does not use."""
    plan = read_plan(path)
    tally: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    trials: Counter[tuple[str, str]] = Counter()
    jobs = [(path, plan.rehearse_from + i) for i in range(seeds)]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        for rows in pool.map(play_without_docker, jobs, chunksize=2):
            for row in rows:
                tally[row["case"], row["method"]][row["grade"]] += 1
                trials[row["case"], row["method"]] += row["trials"]
    table: list[dict[str, Any]] = [
        {"case": case, "method": method, "trials": trials[case, method] / seeds, **counts}
        for (case, method), counts in tally.items()
    ]
    for row in table:
        wrong = seeds - row.get("right", 0) - row.get("undecided", 0)
        print(
            f"{row['case']:34} {row['method']:26} right {100 * row.get('right', 0) / seeds:5.1f}%  "
            f"mistakes {100 * wrong / seeds:5.1f}%  {row['trials']:5.1f} trials"
        )
    return table


def save(path: Path, content: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=1) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, help="folder for logs and trial files")
    parser.add_argument("--save", type=Path, help="write the results table to this JSON file")
    parser.add_argument("--only", action="append", help="run only this case (repeatable)")
    parser.add_argument("--methods", action="append", help="run only this method (repeatable)")
    parser.add_argument("--rehearse", type=int, metavar="SEEDS", help="no Docker, other seeds")
    args = parser.parse_args()
    # The saved file names the command that made it, so it is the command as it was typed.
    command = shlex.join(["uv", "run", "python", "-m", "blamebox.containerbench", *sys.argv[1:]])
    if args.rehearse:
        source = provenance(command, args.plan)
        table = rehearse(args.plan, args.rehearse)
        if args.save:
            save(args.save, {**source, "seeds": args.rehearse, "rows": table})
        return
    if not args.out:
        parser.error("--out is needed")
    plan = read_plan(args.plan)
    if args.methods:
        plan = replace(plan, methods={m: plan.methods[m] for m in args.methods})
    cases = [c for c in plan.cases if not args.only or c.name in args.only]
    if args.only and len(cases) != len(set(args.only)):
        parser.error(f"cases are: {', '.join(c.name for c in plan.cases)}")

    source, began = provenance(command, args.plan), time.monotonic()
    rows: list[dict[str, Any]] = []
    mismatches: list[str] = []
    containers = 0
    with asyncio.Runner() as loop:
        for case in cases:
            print(f"\n{case.name}", flush=True)
            played, log = play(plan, case, plan.seed, args.out / case.folder, loop, real=True)
            for row in played:
                print(
                    f"  {row['method']:26} {row['grade']:10} {row['trials']:3} trials  "
                    f"{row['answer']}",
                    flush=True,
                )
            rows += played
            containers += len(log.outcomes)
            mismatches += [
                trial
                for trial, outcome in log.outcomes.items()
                if outcome.passed
                is not predict(
                    plan.mix(case, plan.seed, log.launches[trial].config), log.launches[trial].cell
                )
            ]
    print(f"\n{containers} trials run in Docker, {len(mismatches)} did not match their config.")
    if args.save:
        content = {
            **source,
            "seconds": round(time.monotonic() - began),
            "containers": containers,
            "mismatches": mismatches,
            "rows": rows,
        }
        save(args.save, content)
    if mismatches:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
