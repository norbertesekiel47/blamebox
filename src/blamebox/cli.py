"""The command line: plan, run, report."""

import argparse
import asyncio
import math
import shlex
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

from blamebox.config import Change, Config, ConfigError, Mix, compare, load, mix, short, tie
from blamebox.engine import Belief, Outcome, Settings, Trial, Verdict
from blamebox.explanations import Kind, build_space
from blamebox.runner import (
    Budget,
    Launch,
    Log,
    Runner,
    Task,
    find_tasks,
    read_json,
    run_tag,
    save_json,
)
from blamebox.runner import Outcome as TrialOutcome
from blamebox.search import (
    CRASHES,
    NEED_EACH_OTHER,
    NOTHING_MUCH,
    ONLY_HERE,
    Confirmation,
    confirm,
    confirmation_size,
    hardest_hit,
    raise_it,
    search,
    sentence,
)


@dataclass(frozen=True)
class Study:
    """Everything a run needs, checked before anything is spent."""

    good: Config
    bad: Config
    changes: tuple[Change, ...]
    tasks: tuple[Task, ...]
    max_trials: int
    max_dollars: float
    dollars_per_trial: float
    parallel: int
    confirm_repeats: int
    seed: int

    @property
    def confirm_trials(self) -> int:
        return confirmation_size(len(self.tasks), self.confirm_repeats)

    @property
    def search_trials(self) -> int:
        return self.max_trials - self.confirm_trials

    @property
    def search_dollars(self) -> float:
        return self.max_dollars - self.confirm_trials * self.dollars_per_trial

    def problem(self) -> str | None:
        """Why these caps leave no room for a run, if they do."""
        opening = 2 * len(self.tasks)
        needed = (self.confirm_trials + opening) * self.dollars_per_trial
        split = f"confirming takes {self.confirm_trials} trials and the opening {opening}"
        if self.search_trials < opening:
            return (
                f"{self.max_trials} trials are too few: {split}. "
                "Raise --max-trials or lower --confirm-repeats"
            )
        if self.max_dollars < needed:
            return (
                f"${self.max_dollars:.2f} is too little: {split}, which is ${needed:.2f} at "
                f"${self.dollars_per_trial:.2f} each. Raise --max-dollars, lower "
                "--confirm-repeats, or lower --dollars-per-trial if your trials cost less"
            )
        return None

    def settings(self) -> Settings:
        return Settings(
            changes=len(self.changes),
            tasks=len(self.tasks),
            max_trials=self.search_trials,
            parallel=self.parallel,
            seed=self.seed,
        )

    def mix(self, config: int) -> Mix:
        return mix(self.good, self.bad, self.changes, config)

    def describe(self) -> dict[str, Any]:
        """What the report needs, and what must match when a run carries on. Holds no secrets."""
        return {
            "changes": [{"label": c.label, "detail": c.detail} for c in self.changes],
            "tasks": [t.name for t in self.tasks],
            "task_contents": [t.content for t in self.tasks],
            "good": self.mix(0).fingerprint(),
            "bad": self.mix(2 ** len(self.changes) - 1).fingerprint(),
            "settings": {
                k: getattr(self, k)
                for k in (
                    "max_trials",
                    "max_dollars",
                    "dollars_per_trial",
                    "parallel",
                    "confirm_repeats",
                    "seed",
                )
            },
        }


LIMITS = ("max_trials", "max_dollars", "confirm_repeats")
"""These may be raised when a run carries on, for a budget that was too small."""


def _flag(setting: str) -> str:
    return f"--{setting.replace('_', '-')}"


def must_match(described: dict[str, Any]) -> dict[str, Any]:
    """The parts of a description that make two runs the same run, under names a user knows."""
    return {
        **{_flag(k): v for k, v in described["settings"].items() if k not in LIMITS},
        "changes": [c["label"] for c in described["changes"]],
        "good config": described["good"],
        "bad config": described["bad"],
        "tasks": [described["tasks"], described.get("task_contents")],
    }


def _count(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"should be a whole number above 0, not {text}")
    return int(text)


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(_count(part.strip()) for part in text.split(","))


def _dollars(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"should be an amount above 0, not {text}")
    return value


def _arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blamebox", description="Find which change made your coding agent worse."
    )
    parser.add_argument("--version", action="version", version=f"blamebox {version('blamebox')}")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("plan", "list the changes and what a run may cost, without running anything"),
        ("run", "search for the culprit, confirm it and write the report. Resumes by itself"),
    ):
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.add_argument("good", type=Path, help="config that worked (YAML)")
        command.add_argument("bad", type=Path, help="config that got worse (YAML)")
        command.add_argument("--tasks", type=Path, required=True, help="folder of Harbor tasks")
        command.add_argument(
            "--max-trials", type=_count, default=400, help="hard cap (default 400)"
        )
        command.add_argument(
            "--max-dollars", type=_dollars, default=10.0, help="hard cap (default 10)"
        )
        command.add_argument(
            "--dollars-per-trial",
            type=_dollars,
            default=0.05,
            help="set aside per trial until real costs are known (default 0.05)",
        )
        command.add_argument(
            "--parallel", type=_count, default=4, help="trials at once (default 4)"
        )
        command.add_argument(
            "--confirm-repeats",
            type=_count,
            default=2,
            help="new trials per task and config to check the culprit with (default 2)",
        )
        command.add_argument(
            "--tie",
            type=_numbers,
            action="append",
            default=[],
            metavar="N,N",
            help="treat these changes, by their number in the plan, as one. For parts that only "
            "work together. Can be given more than once",
        )
        command.add_argument("--seed", type=int, default=0)
        if name == "run":
            command.add_argument("--out", type=Path, required=True, help="folder for this run")
    report = commands.add_parser("report", help="write the HTML report of a run again")
    report.add_argument("run", type=Path, help="folder given to --out")
    return parser


def _study(args: argparse.Namespace) -> Study:
    good, bad = load(args.good), load(args.bad)
    return Study(
        good=good,
        bad=bad,
        changes=tie(compare(good, bad), args.tie),
        tasks=find_tasks(args.tasks),
        max_trials=args.max_trials,
        max_dollars=args.max_dollars,
        dollars_per_trial=args.dollars_per_trial,
        parallel=args.parallel,
        confirm_repeats=args.confirm_repeats,
        seed=args.seed,
    )


def refusal(study: Study) -> str | None:
    """Why a run would be refused: a config Harbor cannot use, or limits that leave no room."""
    from blamebox.harbor_trials import check

    for side, config in (("good", 0), ("bad", 2 ** len(study.changes) - 1)):
        try:
            check(study.mix(config))
        except ConfigError as error:
            return f"the {side} config will not start. {error}"
    return study.problem()


def plan(study: Study) -> str:
    each, labels = study.dollars_per_trial, [short(c.label, 44) for c in study.changes]
    width = max(map(len, labels))
    lines = [f"{len(study.changes)} changes between good and bad"]
    lines += [
        f"  {i:>2}  {label:{width}}  {c.detail}"
        for i, (label, c) in enumerate(zip(labels, study.changes, strict=True), 1)
    ]
    rows = (
        ("opening, good and bad", 2 * len(study.tasks)),
        ("whole search", study.search_trials),
        ("confirming the culprit", study.confirm_trials),
    )
    caps = f"{study.max_trials} trials or ${study.max_dollars:.2f}"
    lines += [
        "",
        f"{len(study.tasks)} tasks, {2 ** len(study.changes)} possible mixes of the two configs",
        "",
        f"{'Trials':26}{'at most':>9}{f'at ${each:.2f} each':>17}",
        *(f"  {label:24}{count:>9}{f'${count * each:.2f}':>17}" for label, count in rows),
        "",
        f"It stops at {caps}, whichever comes first.",
        "A search usually ends well before its cap, as soon as one explanation is 97% likely.",
    ]
    return "\n".join(lines)


def leader(belief: Belief, study: Study) -> str:
    top = int(belief.probability.argmax())
    if belief.probability[top] < 0.25:
        return "nothing stands out yet"
    explanation = build_space(len(study.changes)).explanations[top]
    names = [c.label for c in study.changes]
    return f"{100 * belief.probability[top]:3.0f}%  {explanation.describe(names)}"


def verdict_text(verdict: Verdict, study: Study) -> str:
    names = [c.label for c in study.changes]
    if verdict.outcome is Outcome.NAMED and verdict.explanation:
        extra = f", and {CRASHES}" if verdict.reason == CRASHES else ""
        return f"It was: {verdict.explanation.describe(names)}{extra}"
    if verdict.outcome is Outcome.NO_REGRESSION:
        text = f"No regression: {NOTHING_MUCH}"
        if verdict.explanation and verdict.explanation.kind is Kind.SPLIT:
            text += ". " + NEED_EACH_OTHER.format(*(names[c] for c in verdict.explanation.changes))
        return text
    return f"Can't tell: {verdict.reason}"


def check_same_run(before: dict[str, Any], now: dict[str, Any], out: Path) -> None:
    """Refuse to carry on a run with other configs or tasks, or with less money than it had."""
    old, new = must_match(before), must_match(now)
    differs = [name for name in new if old.get(name) != new[name]]
    if differs:
        raise ConfigError(
            f"{out} holds a run with a different value for {', '.join(differs)}. "
            "Give this one a new --out"
        )
    for limit in LIMITS:
        had = before["settings"][limit]
        if now["settings"][limit] < had:
            raise ConfigError(
                f"{out} holds a run with {_flag(limit)} {had}. A limit can be raised to carry on, "
                "not lowered"
            )


async def run(study: Study, out: Path, command: str = "") -> Verdict:
    from blamebox.harbor_trials import executor, remove_leftovers

    described = study.describe()
    if (out / "run.json").exists():
        check_same_run(read_json(out / "run.json"), described, out)
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "results.jsonl")
    versions = {p: version(p) for p in ("blamebox", "harbor")}
    save_json(out / "run.json", {**described, "versions": versions, "command": command})

    def show(launch: Launch, outcome: TrialOutcome) -> None:
        result = {True: "pass", False: "fail", None: "crash"}[outcome.passed]
        why = f"  {', '.join(outcome.exceptions)}" if outcome.exceptions else ""
        print(f"    {result:5}  config {launch.config:<5} {launch.task}{why}", flush=True)

    budget = Budget(study.search_trials, study.search_dollars, study.dollars_per_trial)
    runner = Runner(
        log=log,
        tasks=study.tasks,
        fingerprint=lambda config: study.mix(config).fingerprint(),
        execute=executor(study.mix, study.tasks, out.resolve()),
        budget=budget,
        tag=run_tag(out),
        on_trial=show,
    )
    runner.charge_past()
    if log.launches:
        lost = log.lost()
        cut_off = f" Cut off, and counted as spent: {len(lost)}." if lost else ""
        print(f"Carrying on after {budget.trials} trials and ${budget.spent:.2f}.{cut_off}")
        remove_leftovers(lost)

    def on_step(history: list[Trial], belief: Belief) -> None:
        print(f"{len(history):4} trials  ${budget.spent:6.2f}  {leader(belief, study)}", flush=True)

    settings = study.settings()
    verdict, history = await search(runner, settings, on_step)
    print("\n" + verdict_text(verdict, study))
    if more := raise_it(verdict.reason, described["settings"], len(study.tasks)):
        print(more)
    confirmation: Confirmation | None = None
    narrow: list[str] = []
    crashes = verdict.reason == CRASHES
    if verdict.outcome is Outcome.NAMED and verdict.explanation and not crashes:
        budget.max_trials, budget.max_dollars = study.max_trials, study.max_dollars
        print(f"\nConfirming with {study.confirm_trials} fresh trials")
        confirmation = await confirm(runner, verdict.explanation, settings, study.confirm_repeats)
        print(" ".join(sentence(s) for s in (confirmation.result, confirmation.cut_short) if s))
        for c in (confirmation.adding, confirmation.removing, confirmation.leftover):
            drop, low, high = (100 * x for x in c.drop)
            size = f"{drop:.0f} points lower" if c.holds else "no clear drop"
            print(f"  {c.question}: {size}, between {low:.0f} and {high:.0f}")
        if not confirmation.adding.holds and not confirmation.removing.holds:
            hit = hardest_hit(history, verdict.explanation, len(study.tasks))
            narrow = [study.tasks[t].name for t in hit]
        if narrow:
            print(ONLY_HERE.format(" and ".join(narrow)))
    save_json(
        out / "verdict.json",
        {
            "outcome": verdict.outcome,
            "kind": verdict.explanation.kind if verdict.explanation else None,
            "changes": list(verdict.explanation.changes) if verdict.explanation else [],
            "probability": verdict.probability,
            "reason": verdict.reason,
            "text": verdict_text(verdict, study),
            "confirmation": {
                side: {**asdict(c), "drop": c.drop}
                for side, c in (
                    ("adding", confirmation.adding),
                    ("removing", confirmation.removing),
                    ("leftover", confirmation.leftover),
                )
            }
            if confirmation
            else None,
            "confirmation_result": confirmation.result if confirmation else None,
            "confirmation_cut_short": confirmation.cut_short if confirmation else None,
            "narrow": narrow,
            "trials": budget.trials,
            "dollars": budget.spent,
        },
    )
    log.close()
    return verdict


def _plain(error: Exception) -> str:
    """What went wrong with a file, without the error number."""
    if isinstance(error, FileNotFoundError):
        return f"there is no {error.filename}"
    if isinstance(error, NotADirectoryError):
        return f"{error.filename} is a file, and this needs a folder"
    if isinstance(error, IsADirectoryError):
        return f"{error.filename} is a folder, and this needs a file"
    return str(error)


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments().parse_args(argv)
    try:
        if args.command == "report":
            from blamebox.report import write_report

            print(write_report(args.run))
            return 0
        study = _study(args)
        problem = refusal(study)
        if args.command == "plan":
            print(plan(study) + "\nNothing has been run.")
            if problem:
                print(f"\nA run would be refused: {problem.rstrip('.')}.")
            return 2 if problem else 0
        if problem:
            raise ConfigError(problem)
        print(plan(study) + "\n")
        typed = shlex.join(["uv", "run", "blamebox", *(sys.argv[1:] if argv is None else argv)])
        asyncio.run(run(study, args.out, typed))
        from blamebox.report import write_report

        print(f"\nReport: {write_report(args.out)}")
        return 0
    except (ConfigError, OSError) as error:
        print(f"blamebox: {_plain(error)}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to carry on.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
