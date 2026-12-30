"""The simulated benchmark: every method, on every case, at every budget, on the same worlds.

    uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json

The TOML file holds the cases, budgets, seeds and method settings. It is committed before the
held-out seeds are run, and the results file records its hash and the commit it ran at.
"""

import argparse
import hashlib
import json
import os
import platform
import shlex
import subprocess
import sys
import time
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from blamebox.engine import Outcome, Verdict
from blamebox.explanations import NO_REGRESSION, Explanation
from blamebox.stats import paired_difference, wilson
from blamebox.worlds import Case, World, build


@dataclass(frozen=True)
class Plan:
    cases: tuple[Case, ...]
    supported: frozenset[str]
    """Cases with an answer the method claims to be able to give."""
    rounds: tuple[int, ...]
    """Budgets, as how often the fixed designs can run each of their configs on each task."""
    methods: dict[str, dict[str, Any]]
    """Per method, options shared by every budget plus a table per budget under `at`."""
    first_seed: int
    worlds: int

    def options(self, method: str, rounds: int) -> dict[str, Any]:
        shared = {k: v for k, v in self.methods[method].items() if k != "at"}
        at_budget: dict[str, Any] = self.methods[method].get("at", {}).get(str(rounds), {})
        return shared | at_budget


def load(path: Path, seeds: str = "held-out") -> Plan:
    raw = tomllib.loads(path.read_text())
    cases = tuple(
        Case(**{k: v for k, v in c.items() if k not in ("supported", "why")}) for c in raw["case"]
    )
    return Plan(
        cases=cases,
        supported=frozenset(c["name"] for c in raw["case"] if c["supported"]),
        rounds=tuple(raw["rounds"]),
        methods=raw["method"],
        first_seed=raw["seeds"][seeds]["first"],
        worlds=raw["seeds"][seeds]["worlds"],
    )


@dataclass(frozen=True)
class Score:
    case: str
    method: str
    rounds: int
    seed: int
    grade: str
    trials: int
    dollars: float
    check: str = ""
    """How checking the culprit Blamebox named ended, as the headline says it: "It was"..."""
    check_trials: int = 0


CHECK_ROUNDS = 6
"""The default of the command line."""


def cap(case: Case, rounds: int) -> int:
    return rounds * case.budget * (case.changes + 2) * case.tasks


UNFINISHED = Verdict(Outcome.CANT_TELL, None, float("nan"), "trial budget used up")


def grade(verdict: Verdict, truth: Explanation | None) -> str:
    """right, half, wrong, accused, cleared or undecided.

    `accused`: named something when nothing regressed. `cleared`: said nothing regressed when
    something had. `half`: named one member of a guilty pair, which counts as wrong everywhere.
    `truth` is None when the cause is too big to name, so declining is the right answer.
    """
    if verdict.outcome is Outcome.CANT_TELL:
        return "right" if truth is None else "undecided"
    if verdict.outcome is Outcome.NO_REGRESSION:
        return "right" if truth == NO_REGRESSION else "cleared"
    if truth == NO_REGRESSION:
        return "accused"
    if verdict.explanation == truth:
        return "right"
    named = set(verdict.explanation.changes) if verdict.explanation else set()
    return "half" if truth and named < set(truth.changes) else "wrong"


def check_name(world: World, verdict: Verdict) -> tuple[str, int]:
    """Check a named culprit the way the tool does, with new trials from the same world."""
    from blamebox.search import compare_arms, confirmation_arms, confirmation_size

    if verdict.outcome is not Outcome.NAMED or not verdict.explanation:
        return "", 0
    arms, start = confirmation_arms(verdict.explanation, world.changes), len(world.history)
    world.max_trials = start + confirmation_size(world.tasks, CHECK_ROUNDS)
    while True:
        world.run_all([(c, t) for t in range(world.tasks) for c in arms])
        fresh = world.history[start:]
        found = compare_arms(fresh, verdict.explanation, world.changes, CHECK_ROUNDS)
        if found.settled or not world.left:
            return str(found.standing), len(fresh)


def play(job: tuple[Case, int], plan: Plan) -> list[Score]:
    """Every method and budget on one world."""
    from blamebox.methods import best_guess, make, settings_for

    case, seed = job
    scores: list[Score] = []

    def add(name: str, rounds: int, verdict: Verdict, truth: Explanation | None) -> None:
        dollars = sum(t.cost for t in used)
        scores.append(
            Score(case.name, name, rounds, seed, grade(verdict, truth), len(used), dollars)
        )

    # The search does not look at its cap until it reaches it, so one run at the largest budget
    # also holds the runs at the smaller ones. A test checks this.
    world = build(case, seed, cap(case, max(plan.rounds)))
    final = make("blamebox", plan.options("blamebox", 0))(world, seed)
    searched = list(world.history)
    check, fresh = check_name(world, final)
    for rounds in plan.rounds:
        used = searched[: cap(case, rounds)]
        finished = len(searched) <= cap(case, rounds) and final.reason != UNFINISHED.reason
        add("blamebox", rounds, final if finished else UNFINISHED, world.truth)
        if finished:
            scores[-1] = replace(scores[-1], check=check, check_trials=fresh)
        guess = final if finished else best_guess(used, settings_for(world, seed))
        add("blamebox, best guess", rounds, guess, world.truth)

    for name in plan.methods:
        if name.startswith("blamebox"):
            continue
        for rounds in plan.rounds:
            world = build(case, seed, cap(case, rounds))
            verdict = make(name, plan.options(name, rounds))(world, seed)
            used = world.history
            add(name, rounds, verdict, world.truth)
    return scores


def one_thread_each() -> None:
    """One linear algebra thread per process. Call it before the workers import numpy."""
    for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[variable] = "1"


def run(plan: Plan, workers: int) -> list[Score]:
    one_thread_each()
    seeds = range(plan.first_seed, plan.first_seed + plan.worlds)
    jobs = [(case, seed) for seed in seeds for case in plan.cases]
    with get_context("spawn").Pool(workers) as pool:
        batches = pool.imap_unordered(partial(play, plan=plan), jobs, chunksize=8)
        scores = [score for batch in batches for score in batch]
    return sorted(scores, key=lambda s: (s.case, s.method, s.rounds, s.seed))


GRADES = ("right", "half", "wrong", "accused", "cleared", "undecided")


def summarise(scores: Iterable[Score]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, int], list[Score]] = defaultdict(list)
    for s in scores:
        groups[s.case, s.method, s.rounds].append(s)
    rows = []
    for (case, method, rounds), group in groups.items():
        counts = {g: sum(s.grade == g for s in group) for g in GRADES}
        rows.append(
            {
                "case": case,
                "method": method,
                "rounds": rounds,
                "worlds": len(group),
                **counts,
                "trials": round(sum(s.trials for s in group) / len(group), 1),
                "dollars": round(sum(s.dollars for s in group) / len(group), 2),
            }
        )
    return rows


def _percent(hits: int, total: int) -> str:
    return f"{100 * hits / total:5.1f}" if total else "    -"


def named_right(row: dict[str, Any]) -> tuple[int, int]:
    """Culprits named correctly, out of all culprits named. Only for cases with a nameable cause."""
    return row["right"], row["right"] + row["half"] + row["wrong"]


def tables(rows: list[dict[str, Any]], plan: Plan) -> str:
    causes = {c.name: c.cause for c in plan.cases}
    out = []
    for rounds in plan.rounds:
        for case in plan.cases:
            out.append(f"\n{case.name}  (cause: {case.cause}, at most {cap(case, rounds)} trials)")
            out.append(
                f"  {'method':30}{'right%':>8}{'wrong%':>8}{'cleared%':>10}"
                f"{'undecided%':>12}{'names ok%':>11}{'trials':>8}{'dollars':>9}"
            )
            for method in plan.methods:
                row = next(
                    r
                    for r in rows
                    if (r["case"], r["method"], r["rounds"]) == (case.name, method, rounds)
                )
                n = row["worlds"]
                bad_names = row["half"] + row["wrong"] + row["accused"]
                nameable = causes[case.name] in ("one", "together", "either")
                names = _percent(*named_right(row)) if nameable else "    -"
                out.append(
                    f"  {method:30}{_percent(row['right'], n):>8}{_percent(bad_names, n):>8}"
                    f"{_percent(row['cleared'], n):>10}{_percent(row['undecided'], n):>12}"
                    f"{names:>11}{row['trials']:8.0f}{row['dollars']:9.2f}"
                )
    return "\n".join(out)


MISTAKES = ("half", "wrong", "accused", "cleared")


def net(result: str) -> int:
    """+1 for a right verdict, -1 for a wrong one, 0 for declining."""
    return 1 if result == "right" else -1 if result in MISTAKES else 0


def headline(scores: list[Score], plan: Plan) -> list[dict[str, Any]]:
    """Every method over all supported cases together, and how far Blamebox is ahead of it.

    The gap is in net score, paired by world, with a 95% interval.
    """
    found: dict[tuple[str, int], dict[tuple[str, int], Score]] = defaultdict(dict)
    for s in scores:
        if s.case in plan.supported:
            found[s.method, s.rounds][s.case, s.seed] = s
    out = []
    for rounds in plan.rounds:
        keys = sorted(found["blamebox", rounds])
        nets = {m: [net(found[m, rounds][k].grade) for k in keys] for m in plan.methods}
        for method in plan.methods:
            group = [found[method, rounds][k] for k in keys]
            row = {
                "rounds": rounds,
                "method": method,
                "worlds": len(keys),
                "right": sum(s.grade == "right" for s in group) / len(keys),
                "mistakes": sum(s.grade in MISTAKES for s in group) / len(keys),
                "net": sum(nets[method]) / len(keys),
                "trials": sum(s.trials for s in group) / len(keys),
                "dollars": sum(s.dollars for s in group) / len(keys),
            }
            for ours, label in (("blamebox", "ahead"), ("blamebox, best guess", "guess_ahead")):
                row[label] = [round(x, 4) for x in paired_difference(nets[ours], nets[method])]
            out.append(row)
    return out


def checks(scores: Iterable[Score], plan: Plan) -> dict[str, dict[str, float]]:
    """How the headline opens for right names and for wrong ones, once they have been checked."""
    out: dict[str, dict[str, float]] = {}
    for grades in ("right", "wrong"):
        group = [
            s
            for s in scores
            if s.method == "blamebox" and s.rounds == max(plan.rounds) and s.check
            if (s.grade == "right") is (grades == "right")
        ]
        out[grades] = {
            **Counter(s.check for s in group),
            "average trials": round(sum(s.check_trials for s in group) / max(len(group), 1), 1),
        }
    return out


def goals(rows: list[dict[str, Any]], plan: Plan, method: str = "blamebox") -> list[dict[str, Any]]:
    """The two promises, checked in every case where they apply."""
    causes = {c.name: c.cause for c in plan.cases}
    out = []
    for row in rows:
        if row["method"] != method or row["case"] not in plan.supported:
            continue
        if causes[row["case"]] == "none":
            hits, total = row["accused"], row["worlds"]
            promise, met = "at most 5% falsely accused", hits <= 0.05 * total
        else:
            hits, total = named_right(row)
            promise, met = "at least 90% of names right", total > 0 and hits >= 0.9 * total
        low, high = wilson(hits, total)
        out.append(
            {
                "case": row["case"],
                "rounds": row["rounds"],
                "promise": promise,
                "hits": hits,
                "of": total,
                "low": round(low, 4),
                "high": round(high, 4),
                "met": bool(met),
            }
        )
    return out


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    return done.stdout.strip()


def provenance(module: str, plan: Path) -> dict[str, Any]:
    """What a results file needs to be traced back: the command as typed, the commit and the plan.

    Result files do not count as changes: benchmarks rewrite them and never read them.
    """
    code = (":(top)", ":(top,exclude)bench/results")
    return {
        "command": shlex.join(["uv", "run", "python", "-m", module, *sys.argv[1:]]),
        "commit": _git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(_git("status", "--porcelain", "-uno", "--", *code)),
        "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
        "machine": platform.platform(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("plan", type=Path)
    parser.add_argument("--seeds", choices=("held-out", "development"), default="held-out")
    parser.add_argument("--worlds", type=int, help="fewer worlds per case, for a quick look")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) * 2 // 3))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    plan = load(args.plan, args.seeds)
    if args.worlds:
        plan = Plan(**{**plan.__dict__, "worlds": args.worlds})
    source = provenance("blamebox.simbench", args.plan)
    started = time.time()
    scores = run(plan, args.workers)
    rows = summarise(scores)
    print(tables(rows, plan))
    print("\nAll supported cases together. Net is right minus mistakes. Ahead is Blamebox's lead")
    print("in net score, for its verdicts and for its best guesses, with 95% intervals.")
    for h in headline(scores, plan):
        if h["method"] == "blamebox":
            print(
                f"\n  {'budget ' + str(h['rounds']) + 'x':28}{'right%':>7}{'mistakes%':>11}"
                f"{'net':>7}{'trials':>8}{'dollars':>9}   {'ahead':22}ahead, best guess"
            )
        verdicts, guesses = (
            f"{100 * h[k][0]:+5.1f} [{100 * h[k][1]:+.1f}, {100 * h[k][2]:+.1f}]"
            for k in ("ahead", "guess_ahead")
        )
        print(
            f"  {h['method']:28}{100 * h['right']:7.1f}{100 * h['mistakes']:11.1f}"
            f"{100 * h['net']:7.1f}{h['trials']:8.0f}{h['dollars']:9.2f}   {verdicts:22}{guesses}"
        )
    print("\nPromises")
    for g in goals(rows, plan):
        mark = "met   " if g["met"] else "MISSED"
        print(f"  {mark} {g['rounds']}x {g['case']:32} {g['promise']}: {g['hits']} of {g['of']}")
    print("\nHow the headline opens after the check, at the largest budget")
    for name, said in checks(scores, plan).items():
        print(f"  {name} names: " + ", ".join(f"{what} {n}" for what, n in sorted(said.items())))
    seconds = round(time.time() - started, 1)
    print(f"\n{len(scores)} runs in {seconds} s")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            **source,
            "seeds": {"set": args.seeds, "first": plan.first_seed, "worlds": plan.worlds},
            "seconds": seconds,
            "headline": headline(scores, plan),
            "goals": goals(rows, plan),
            "checks": checks(scores, plan),
            "rows": rows,
        }
        args.out.write_text(json.dumps(payload, indent=1) + "\n")
        detail = args.out.with_suffix(".worlds.jsonl")
        detail.write_text("".join(json.dumps(asdict(s)) + "\n" for s in scores))
        print(f"wrote {args.out} and {detail}")


if __name__ == "__main__":
    main()
