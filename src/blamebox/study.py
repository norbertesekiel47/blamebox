"""The real-agent study: is each planted regression real, and does Blamebox find it?

    uv run python -m blamebox.study bench/study/study.toml truth  --out runs/study --max-dollars N
    uv run python -m blamebox.study bench/study/study.toml search --out runs/study --max-dollars N
    uv run python -m blamebox.study bench/study/followup.toml followup --out ... --max-dollars N

`truth` measures every planted regression in a run of its own. `search` then runs Blamebox on each
case as a user would. `followup` measures the plants again, among the harmless changes. All cost
real money. All carry on where they stopped if run again.
"""

import argparse
import asyncio
import json
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from blamebox.cli import Study
from blamebox.cli import run as run_search
from blamebox.config import ConfigError, Mix, compare, load
from blamebox.containerbench import save
from blamebox.explanations import NO_REGRESSION, Explanation, Kind
from blamebox.report import write_report
from blamebox.runner import Budget, Log, Runner, Task, find_tasks, read_log, run_tag
from blamebox.simbench import grade, provenance
from blamebox.stats import difference


@dataclass(frozen=True)
class Planted:
    name: str
    truth: Explanation
    study: Study

    def arms(self) -> tuple[int, ...]:
        """The configs that show whether the plant works, next to the good one."""
        bits = [1 << c for c in self.truth.changes]
        if not bits:
            return (2 ** len(self.study.changes) - 1,)
        return (*bits, sum(bits)) if self.truth.kind is Kind.TOGETHER else tuple(bits)

    def in_company(self) -> tuple[int, ...]:
        """The configs that show whether the plant still does harm among the harmless changes."""
        bad = 2 ** len(self.study.changes) - 1
        either = self.truth.changes if self.truth.kind is Kind.EITHER else ()
        return (bad, *(bad - (1 << c) for c in either))


def read_study(path: Path) -> tuple[dict[str, Any], tuple[Planted, ...]]:
    raw = tomllib.loads(path.read_text())
    if "study" in raw:  # a follow-up names the study it follows
        raw = tomllib.loads(Path(raw["study"]).read_text()) | raw
    good, tasks = load(Path(raw["good"])), find_tasks(Path(raw["tasks"]))
    planted = []
    for case in raw["case"]:
        bad = load(Path(raw["cases"]) / case["name"] / "bad.yaml")
        changes = compare(good, bad)
        guilty = tuple(sorted([c.label for c in changes].index(label) for label in case["culprit"]))
        study = Study(
            good=good,
            bad=bad,
            changes=changes,
            tasks=tasks,
            max_trials=raw["search"]["max_trials"],
            max_dollars=raw["search"]["max_dollars"],
            dollars_per_trial=raw["dollars_per_trial"],
            parallel=raw["parallel"],
            confirm_repeats=raw["search"]["confirm_repeats"],
            seed=0,
        )
        truth = Explanation(Kind(case["kind"]), guilty) if guilty else NO_REGRESSION
        planted.append(Planted(case["name"], truth, study))
    return raw, tuple(planted)


def spent(folder: Path, estimate: float) -> float:
    """Everything the logs under a folder say was paid. A trial of unknown cost is an estimate."""
    return sum(
        estimate if outcome is None or outcome.cost is None else outcome.cost
        for log in folder.rglob("results.jsonl")
        for _, outcome in read_log(log)
    )


# --- Part 1 and the follow-up ------------------------------------------------------------------


def worse(harmed: tuple[int, int], healthy: tuple[int, int]) -> bool:
    return difference(*harmed, *healthy)[1] > 0


def holds(planted: Planted, rates: dict[str, tuple[int, int]], good: tuple[int, int]) -> bool:
    """Whether the larger run agrees with what was planted. The rule is in the plan file."""
    measured = [rates[planted.study.mix(arm).fingerprint()] for arm in planted.arms()]
    match planted.truth.kind:
        case Kind.NONE:
            return not worse(measured[0], good)
        case Kind.TOGETHER:
            *halves, both = measured
            return all(worse(both, other) for other in (good, *halves))
        case _:
            return all(worse(rate, good) for rate in measured)


def still_harmful(
    planted: Planted, rates: dict[str, tuple[int, int]], good: tuple[int, int]
) -> bool:
    """The same for the follow-up, whose rule is in its own plan file."""
    configs = [planted.study.mix(arm).fingerprint() for arm in planted.in_company()]
    return all(worse(rates[config], good) for config in configs)


async def measure(
    raw: dict[str, Any],
    cases: Sequence[Planted],
    out: Path,
    repeats: int,
    max_dollars: float,
    part: str = "truth",
) -> dict[str, Any]:
    from blamebox.harbor_trials import executor, remove_leftovers

    tasks: tuple[Task, ...] = cases[0].study.tasks
    mixes: dict[str, Mix] = {}
    names: dict[str, str] = {}
    for case in cases:
        labels = [c.label for c in case.study.changes]
        for arm in (0, *(case.arms() if part == "truth" else case.in_company())):
            built = case.study.mix(arm)
            chosen = [label for i, label in enumerate(labels) if arm >> i & 1]
            name = "good" if not arm else "good + " + " + ".join(chosen)
            if arm and part != "truth":
                left_out = [label for label in labels if label not in chosen]
                name = " without ".join([f"{case.name}, bad", *left_out])
            mixes.setdefault(built.fingerprint(), built)
            names.setdefault(built.fingerprint(), name)
    arms = list(mixes)

    folder, estimate = out / part, raw["dollars_per_trial"]
    others = spent(out, estimate) - spent(folder, estimate)
    log = Log(folder / "results.jsonl")
    cells = [(a, t) for _ in range(repeats) for t in range(len(tasks)) for a in range(len(arms))]
    runner = Runner(
        log=log,
        tasks=tasks,
        fingerprint=arms.__getitem__,
        execute=executor(lambda arm: mixes[arms[arm]], tasks, folder.resolve()),
        budget=Budget(10**9, max_dollars - others, estimate),
        tag=run_tag(folder),
    )
    runner.charge_past()
    remove_leftovers(log.lost())
    results: dict[str, list[bool]] = {arm: [] for arm in arms}
    crashed = 0
    print(f"{len(arms)} configs, {len(tasks)} tasks, {repeats} times: {len(cells)} trials")
    for start in range(0, len(cells), raw["parallel"]):
        for trial in await runner.batch(part, cells[start : start + raw["parallel"]]):
            if trial.passed is None:
                crashed += 1
            else:
                results[arms[trial.config]].append(trial.passed)
        if runner.stopped:
            log.close()
            raise ConfigError(f"{runner.stopped} after {start} trials. Nothing was scored")
        print(f"  {start + raw['parallel']:4} trials  ${runner.budget.spent:.2f}", flush=True)
    log.close()

    rates = {arm: (sum(r), len(r)) for arm, r in results.items()}
    good = rates[cases[0].study.mix(0).fingerprint()]
    verdict = holds if part == "truth" else still_harmful
    return {
        "configs": [
            {"config": names[arm], "passed": p, "trials": n, "drop": difference(p, n, *good)}
            for arm, (p, n) in rates.items()
        ],
        "cases": {case.name: verdict(case, rates, good) for case in cases},
        "crashed": crashed,
        "dollars": round(runner.budget.spent, 2),
    }


# --- Part 2 ----------------------------------------------------------------------------------


async def find(
    raw: dict[str, Any], cases: Sequence[Planted], out: Path, max_dollars: float
) -> list[dict[str, Any]]:
    rows = []
    for seed in raw["search"]["seeds"]:  # so that a study cut short has seen every case
        for case in cases:
            study, folder = replace(case.study, seed=seed), out / f"{case.name}-{seed}"
            others = spent(out, study.dollars_per_trial) - spent(folder, study.dollars_per_trial)
            if others + study.max_dollars > max_dollars:
                raise ConfigError(
                    f"${others:.2f} is spent and a search may cost ${study.max_dollars:.2f}, "
                    f"which does not fit under ${max_dollars:.2f}"
                )
            print(f"\n=== {case.name}, seed {seed}", flush=True)
            verdict = await run_search(study, folder)
            write_report(folder)
            rows.append(
                {"case": case.name, "seed": seed, "grade": grade(verdict, case.truth)}
                | summary(folder)
            )
    return rows


def summary(folder: Path) -> dict[str, Any]:
    saved = json.loads((folder / "verdict.json").read_text())
    return {
        "answer": saved["text"],
        "headline": saved["standing"],
        "confirmation": saved["confirmation_result"],
        "trials": saved["trials"],
        "dollars": round(saved["dollars"], 2),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("plan", type=Path)
    parser.add_argument("part", choices=("truth", "search", "followup"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-dollars", type=float, required=True, help="for all of --out")
    parser.add_argument("--repeats", type=int, help="fewer repeats than planned, for a pilot")
    parser.add_argument("--only", action="append", help="run only this case (repeatable)")
    parser.add_argument("--save", type=Path, help="write the results to this JSON file")
    args = parser.parse_args(argv)
    raw, cases = read_study(args.plan)
    cases = tuple(c for c in cases if not args.only or c.name in args.only)
    if not cases:
        parser.error(f"no case is called {', '.join(args.only)}")
    source = provenance("blamebox.study", args.plan)
    result: dict[str, Any]
    if (args.part == "followup") != ("study" in raw):
        parser.error(f"{args.plan} is not a plan for {args.part}")
    if args.part == "followup":  # with nothing planted, part 1 has measured the whole bad config
        cases = tuple(c for c in cases if c.truth.changes)
    if args.part != "search":
        repeats = args.repeats or raw["truth_repeats"]
        result = asyncio.run(measure(raw, cases, args.out, repeats, args.max_dollars, args.part))
        result["repeats"] = repeats
        for row in result["configs"]:
            drop, low, high = (100 * x for x in row["drop"])
            print(
                f"{row['passed']:3}/{row['trials']:<3} {drop:4.0f} points lower "
                f"[{low:.0f}, {high:.0f}]  {row['config']}"
            )
        for name, real in result["cases"].items():
            print(f"{'as planted' if real else 'NOT AS PLANTED':15} {name}")
    else:
        result = {"searches": asyncio.run(find(raw, cases, args.out, args.max_dollars))}
        for row in result["searches"]:
            print(f"{row['case']:22} {row['grade']:10} {row['trials']:3} trials  {row['answer']}")
    if args.save:
        save(args.save, {**source, **result})


if __name__ == "__main__":
    main()
