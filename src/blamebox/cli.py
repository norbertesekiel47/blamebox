"""The command line: plan, run, report."""

import argparse
import asyncio
import math
import shlex
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

from blamebox.config import (
    Change,
    Config,
    ConfigError,
    Mix,
    compare,
    load,
    mix,
    mix_name,
    short,
    tie,
)
from blamebox.engine import Outcome, Settings, Step, Trial, Verdict, infer
from blamebox.explanations import Explanation, Kind, build_space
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
    MOST_ROUNDS,
    NEED_EACH_OTHER,
    NOTHING_MUCH,
    ONLY_HERE,
    Confirmation,
    Standing,
    blamed,
    chance,
    confirm,
    confirmation_size,
    counted,
    hardest_hit,
    kept_for_check,
    likeliest,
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
    def kept(self) -> int:
        """Trials the search has to leave for checking its answer."""
        return kept_for_check(len(self.tasks), self.confirm_repeats)

    @property
    def search_trials(self) -> int:
        return self.max_trials - self.kept

    @property
    def search_dollars(self) -> float:
        return self.max_dollars - self.kept * self.dollars_per_trial

    def problem(self) -> str | None:
        """Why these caps leave no room for a run, if they do."""
        opening = 2 * len(self.tasks)
        needed = (self.kept + opening) * self.dollars_per_trial
        split = f"the check needs room for {self.kept} trials and the opening for {opening}"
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


def _rounds(text: str) -> int:
    if _count(text) > MOST_ROUNDS:
        raise argparse.ArgumentTypeError(f"should be at most {MOST_ROUNDS}, not {text}")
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
            type=_rounds,
            default=6,
            help="how often the check of a culprit may run four configs on every task. It stops as "
            f"soon as the answer is clear (default 6, at most {MOST_ROUNDS})",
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
        command.add_argument(
            "--seed", type=int, default=0, help="breaks ties between equal trials (default 0)"
        )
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
    paid = int(study.max_dollars / each + 1e-9)
    search_trials = min(study.search_trials, max(0, paid - study.kept))
    check = confirmation_size(len(study.tasks), study.confirm_repeats)
    room = min(study.max_trials, paid) - 2 * len(study.tasks)
    width = max(map(len, labels))
    lines = [f"{counted(len(study.changes), 'change')} between good and bad"]
    lines += [
        f"  {i:>2}  {label:{width}}  {c.detail}"
        for i, (label, c) in enumerate(zip(labels, study.changes, strict=True), 1)
    ]
    rows = (
        ("opening, good and bad", 2 * len(study.tasks)),
        ("whole search", search_trials),
        ("checking the culprit", min(check, max(0, room))),
    )
    caps = f"{study.max_trials} trials or ${study.max_dollars:.2f}"
    lines += [
        "",
        f"{counted(len(study.tasks), 'task')}, "
        f"{2 ** len(study.changes):,} possible mixes of the two configs",
        "",
        f"{'Trials':26}{'at most':>9}{f'at ${each:.2f} each':>17}",
        *(f"  {label:24}{count:>9}{f'${count * each:.2f}':>17}" for label, count in rows),
        "",
        f"It stops at {caps}, whichever comes first."
        + (
            f" At ${each:.2f} each, that is after {paid} trials." if paid < study.max_trials else ""
        ),
        "The search usually ends well before its cap, as soon as one explanation is 97% likely.",
        "The check ends as soon as new trials leave no doubt.",
    ]
    if len(study.tasks) < 4:
        lines.append(
            f'\nWith only {counted(len(study.tasks), "task")}, expect "can\'t tell" more often. '
            "More tasks help more than more trials."
        )
    return "\n".join(lines)


def leader(history: list[Trial], step: Step, study: Study) -> str:
    """The likeliest explanation, for the question that the next trials are to answer."""
    belief = step.crashes or step.belief
    if belief is None or not history:
        return "nothing has run yet"
    top = int(belief.probability.argmax())
    if belief.probability[top] < 0.25:
        return "nothing stands out yet"
    explanation = build_space(len(study.changes)).explanations[top]
    names = [c.label for c in study.changes]
    asked = "what makes it crash: " if step.crashes else ""
    return f"{chance(belief.probability[top]):>4}  {asked}{explanation.describe(names)}"


def verdict_text(verdict: Verdict, study: Study, blame: str) -> str:
    """The answer in one line. `blame` opens it: how sure the check left us of the culprit."""
    names = [c.label for c in study.changes]
    if verdict.outcome is Outcome.NAMED and verdict.explanation:
        extra = f", and {CRASHES}" if verdict.reason == CRASHES else ""
        culprit = [names[c] for c in verdict.explanation.changes]
        return f"{blame} {blamed(verdict.explanation.kind, culprit)}{extra}"
    if verdict.outcome is Outcome.NO_REGRESSION:
        text = f"No regression: {NOTHING_MUCH}"
        if verdict.explanation and verdict.explanation.kind is Kind.SPLIT:
            text += ". " + NEED_EACH_OTHER.format(*(names[c] for c in verdict.explanation.changes))
        return text
    return f"Can't tell: {verdict.reason}"


def ending(saved: dict[str, Any]) -> str:
    """What the terminal says last, from the saved verdict."""
    lines = [saved["text"], saved["likeliest"] and sentence(saved["likeliest"]), saved["advice"]]
    if saved["confirmation"]:
        said = (saved["confirmation_result"], saved["confirmation_cut_short"])
        lines.append(" ".join(sentence(s) for s in said if s))
        for c in saved["confirmation"].values():
            drop, low, high = (100 * x for x in c["drop"])
            size = f"{drop:.0f} points lower" if low > 0 else "no clear drop"
            lines.append(f"  {c['question']}: {size}, between {low:.0f} and {high:.0f}")
    if saved["narrow"]:
        lines.append(ONLY_HERE.format(" and ".join(saved["narrow"])))
    return "\n".join(filter(None, lines))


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


LIVE_EVERY = 2.0
"""Seconds between two versions of the report while a run is going."""


def finished(out: Path, described: dict[str, Any]) -> dict[str, Any] | None:
    """The saved verdict, if this run has already ended within the same limits."""
    if not (out / "run.json").exists():
        return None
    before = read_json(out / "run.json")
    check_same_run(before, described, out)
    done = (out / "verdict.json").exists() and before["settings"] == described["settings"]
    return read_json(out / "verdict.json") if done else None


async def run(study: Study, out: Path, command: str = "") -> Verdict:
    from blamebox.harbor_trials import executor, remove_leftovers
    from blamebox.report import write_report

    described = study.describe()
    before = finished(out, described)
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "results.jsonl")
    if before and not log.lost():
        spent = f"{counted(before['trials'], 'trial')} and ${before['dollars']:.2f}"
        print(f"This run is finished, after {spent}. Nothing new was run.\n\n{ending(before)}")
        log.close()
        cause = (
            Explanation(Kind(before["kind"]), tuple(before["changes"])) if before["kind"] else None
        )
        outcome = Outcome(before["outcome"])
        return Verdict(outcome, cause, before["probability"], before["reason"])
    versions = {p: version(p) for p in ("blamebox", "harbor")}
    save_json(out / "run.json", {**described, "versions": versions, "command": command})
    (out / "verdict.json").unlink(missing_ok=True)
    written = time.monotonic()
    print(f"Watch it in {write_report(out, live=True)}")

    def show(launch: Launch, outcome: TrialOutcome) -> None:
        nonlocal written
        result = {True: "pass", False: "fail", None: "crash"}[outcome.passed]
        why = f"  {', '.join(outcome.exceptions)}" if outcome.exceptions else ""
        name = mix_name(launch.config, len(study.changes))
        print(f"    {result:5}  {name:{12 + 3 * (len(study.changes) // 2)}}  {launch.task}{why}")
        sys.stdout.flush()
        if time.monotonic() - written >= LIVE_EVERY:
            write_report(out, live=True)
            written = time.monotonic()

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

    likely = ""

    def on_step(history: list[Trial], step: Step) -> None:
        nonlocal likely
        belief = step.belief or infer(history, settings)
        likely = likeliest(belief, [c.label for c in study.changes])
        said = leader(history, step, study)
        print(f"{len(history):4} trials  ${budget.spent:6.2f}  {said}", flush=True)

    settings = study.settings()
    verdict, history = await search(runner, settings, on_step)
    confirmation: Confirmation | None = None
    narrow: list[str] = []
    crashes = verdict.reason == CRASHES
    if verdict.outcome is Outcome.NAMED and verdict.explanation and not crashes:
        budget.max_trials, budget.max_dollars = study.max_trials, study.max_dollars
        print("\n" + verdict_text(verdict, study, "The search blames"))
        print("Checking that with fresh trials, until the answer is clear")
        confirmation = await confirm(runner, verdict.explanation, settings, study.confirm_repeats)
        if confirmation.standing is Standing.OPEN:
            hit = hardest_hit(history, verdict.explanation, len(study.tasks))
            narrow = [study.tasks[t].name for t in hit]
    standing = confirmation.standing if confirmation else Standing.CONFIRMED
    unsure = verdict.outcome is Outcome.CANT_TELL and any(t.passed is not None for t in history)
    saved = {
        "outcome": verdict.outcome,
        "kind": verdict.explanation.kind if verdict.explanation else None,
        "changes": list(verdict.explanation.changes) if verdict.explanation else [],
        "probability": verdict.probability,
        "reason": verdict.reason,
        "standing": standing,
        "text": verdict_text(verdict, study, standing),
        "likeliest": likely if unsure else "",
        "advice": raise_it(verdict.reason, described["settings"], len(study.tasks)),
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
    }
    save_json(out / "verdict.json", saved)
    print("\n" + ending(saved))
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
        module = argv is None and Path(sys.argv[0]).name == "__main__.py"
        started = ["python", "-m", "blamebox"] if module else ["blamebox"]
        typed = shlex.join(["uv", "run", *started, *(sys.argv[1:] if argv is None else argv)])
        asyncio.run(run(study, args.out, typed))
        from blamebox.report import write_report

        print(f"\nReport: {write_report(args.out)}")
        return 0
    except (ConfigError, OSError) as error:
        print(f"blamebox: {_plain(error)}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        if args.command == "run" and (args.out / "run.json").exists():
            from blamebox.report import write_report

            write_report(args.out)  # so that the page no longer says that the run is going
        print("\nStopped. Run the same command again to carry on.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
