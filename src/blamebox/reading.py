"""Reads a run folder back and works out what the report shows. No HTML in here.

Everything is worked out again from the run's own files, so the page cannot disagree with them.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from blamebox.config import TIED, ConfigError, mix_name
from blamebox.engine import Belief, Settings, Trial, infer
from blamebox.explanations import BIGGER, NO_REGRESSION, Explanation, Kind, build_space, involved
from blamebox.runner import Launch, Outcome, read_json, read_log
from blamebox.search import CRASHES, Standing

RESULT = {True: "pass", False: "fail", None: "crash"}


@dataclass(frozen=True)
class Run:
    """A run folder, read back."""

    folder: Path
    about: dict[str, Any]
    settings: Settings
    verdict: dict[str, Any] | None
    log: list[tuple[Launch, Outcome | None]]
    beliefs: list[tuple[int, Belief]]
    """After each batch of the search: how many trials there were, and what they said."""
    live: bool
    """The run is still going, and writes this page again and again."""

    @property
    def labels(self) -> list[str]:
        return [c["label"] for c in self.about["changes"]]

    def result(self, outcome: Outcome | None) -> str:
        if outcome is None:  # no last line in the log: a trial of a run that is going, or was
            return "running" if self.live else "lost"
        return RESULT[outcome.passed]

    @property
    def about_crashes(self) -> bool:
        """The verdict answers "what makes it crash?". Then the whole page does."""
        return bool(self.verdict and self.verdict["reason"] == CRASHES)

    @property
    def good_word(self) -> str:
        return "finished" if self.about_crashes else "passed"

    @property
    def nothing_worse(self) -> bool:
        return bool(self.verdict and self.verdict["kind"] in (Kind.NONE, Kind.SPLIT))

    @property
    def standing(self) -> Standing | None:
        """What the check made of the culprit, if there is one."""
        return Standing(self.verdict["standing"]) if self.verdict and self.culprits else None

    @property
    def chances(self) -> list[list[float]]:
        """After each batch, the chance of each change to be part of the cause."""
        return [involved(b.probability, len(self.labels)).tolist() for _, b in self.beliefs]

    @property
    def order(self) -> list[int]:
        """The changes as the page shows them everywhere: blamed first, then the likeliest."""
        final = self.chances[-1]
        rest = [c for c in range(len(self.labels)) if c not in self.culprits]
        if not self.nothing_worse:
            rest.sort(key=lambda c: -round(final[c], 2))
        return [*self.culprits, *rest]

    @property
    def learned(self) -> bool:
        """Whether any trial said something about the changes."""
        told = (o and (o.passed is not None or self.about_crashes) for _, o in self.log)
        return any(told) and len(self.beliefs) > 1

    @property
    def fresh(self) -> int:
        """Trials run to confirm, after the search had ended."""
        return sum(launch.phase == "confirm" for launch, _ in self.log)

    @property
    def dollars(self) -> float:
        if self.verdict:
            return float(self.verdict["dollars"])
        return sum(o.cost or 0 for _, o in self.log if o)

    @property
    def culprits(self) -> tuple[int, ...]:
        named = self.verdict and self.verdict["kind"] != Kind.SPLIT
        return tuple(self.verdict["changes"]) if self.verdict and named else ()


def read_run(folder: Path, live: bool = False) -> Run:
    if not (folder / "run.json").is_file():
        raise ConfigError(f"{folder} is not the folder of a run. It has no run.json")
    about, path = read_json(folder / "run.json"), folder / "verdict.json"
    if not {"changes", "tasks", "settings", "versions"} <= about.keys():
        raise ConfigError(f"{folder / 'run.json'} is damaged. It does not describe a run")
    verdict = read_json(path) if path.exists() else None
    log = read_log(folder / "results.jsonl") if (folder / "results.jsonl").exists() else []
    tasks = about["tasks"]
    settings = Settings(len(about["changes"]), len(tasks), about["settings"]["max_trials"])
    run = Run(folder, about, settings, verdict, log, [], live)
    batches: dict[int, list[Trial]] = defaultdict(list)
    for launch, outcome in log:
        if launch.phase == "search" and outcome:
            good = outcome.passed is not None if run.about_crashes else outcome.passed
            batches[launch.batch].append(Trial(launch.config, tasks.index(launch.task), good, 0.0))
    history: list[Trial] = []
    run.beliefs.append((0, infer(history, settings)))
    for number in sorted(batches):
        history = [*history, *batches[number]]
        run.beliefs.append((len(history), infer(history, settings)))
    return run


def split_label(label: str) -> tuple[str, str]:
    """`skill "review"` is of the kind skill and called review. `model` is just the model."""
    if TIED in label:
        # The detail of a tied change names the kind of each part.
        return "tied", " and ".join(split_label(part)[1] for part in label.split(TIED))
    kind, quote, name = label.partition(' "')
    return ("", kind) if not quote else (kind, name.removesuffix('"'))


# --- The chart ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Band:
    """One explanation, or a group of them, and how likely it was after every batch."""

    name: str
    look: str
    share: list[float]


@dataclass(frozen=True)
class Chart:
    """What the chart stacks, from the bottom up. The bands always add up to 100%."""

    bands: list[Band]
    limit: float | None = None
    """How high the lowest band has to reach before the search stops, and what that means."""
    meaning: str = ""

    def leader(self, step: int) -> tuple[str, float] | None:
        """The likeliest band at a moment, unless that is all that nobody has looked at yet."""
        top = max(self.bands, key=lambda band: band.share[step])
        return None if top.look == "rest" else (top.name, top.share[step])


def chart(run: Run) -> Chart:
    if run.nothing_worse:
        fine = [b.nothing_much for _, b in run.beliefs]
        bands = [
            Band("nothing got worse, or by too little to matter", "fine", fine),
            Band("something got worse", "rest", [1 - p for p in fine]),
        ]
        return Chart(bands, Settings.sure_nothing, "enough to say so")
    causes = build_space(len(run.labels)).explanations
    history = np.array([b.probability for _, b in run.beliefs])
    few = {NO_REGRESSION, BIGGER} if len(run.labels) < 3 else {NO_REGRESSION}
    left = {i for i, cause in enumerate(causes) if cause not in few}
    bands = []

    def take(name: str, look: str, part: set[int]) -> None:
        left.difference_update(part)
        bands.append(Band(name, look, history[:, sorted(part)].sum(axis=1).tolist()))

    if run.culprits:
        # The answer, and the two other explanations that came closest to it at any moment.
        answer = int(history[-1].argmax())
        closest = [int(i) for i in np.argsort(-history[1:].max(axis=0)) if i in left - {answer}]
        for i, look in zip([answer, *closest[:2]], ("answer", "r1", "r2"), strict=False):
            alone = ", alone" if causes[i].kind is Kind.ONE else ""
            take(causes[i].describe(run.labels) + alone, look, {i})
    else:
        # The top of the list of changes. The first band is as high as the number in the list. To
        # add up to 100%, the next one leaves out what the first already holds, and so on.
        first = split_label(run.labels[run.order[0]])[1]
        notes = (", alone or with another", f", without {first}", ", without either")
        for c, look, note in zip(run.order, ("suspect", "r1", "r2"), notes, strict=False):
            take(run.labels[c] + note, look, {i for i in left if c in causes[i].changes})
    if left:
        pairs = sum(causes[i] != BIGGER for i in left)
        others = f"another change or pair, {pairs} possible" if pairs else "more than two changes"
        take(others, "rest", set(left))
    clear = "no change makes it crash" if run.about_crashes else "nothing got worse"
    take(clear, "fine", {causes.index(NO_REGRESSION)})
    if not run.culprits:
        return Chart(bands)
    return Chart(bands, Settings.sure, "enough to blame it")


# --- The configs that ran ----------------------------------------------------------------------


@dataclass(frozen=True)
class Mixes:
    """Every config that ran, grouped by whether it holds the culprit, each with its own name."""

    groups: list[tuple[str, list[int]]]
    names: dict[int, str]
    tally: dict[tuple[int, str], Counter[str]]
    """What happened to a config in the search and in the check afterwards."""
    good: tuple[str, ...]
    counted: tuple[str, ...]
    """Which results are good, and which count at all. A crash counts only if it is the question."""

    def count(self, configs: list[int], phase: str = "") -> tuple[int, int]:
        """Good results and all that count, in one phase or in both."""
        phases = [phase] if phase else ["search", "confirm"]
        counts = [self.tally[c, p] for c in configs for p in phases]
        return (
            sum(count[result] for count in counts for result in self.good),
            sum(count[result] for count in counts for result in self.counted),
        )


def mixes(run: Run) -> Mixes:
    tally: dict[tuple[int, str], Counter[str]] = defaultdict(Counter)
    trials: Counter[int] = Counter()
    for launch, outcome in run.log:
        tally[launch.config, launch.phase][run.result(outcome)] += 1
        trials[launch.config] += 1
    k, guilty = len(run.labels), sum(1 << c for c in run.culprits)
    bad = 2**k - 1
    # Most trials first, which puts the good and the bad config at the top of their groups.
    everything = sorted(trials, key=lambda c: (-trials[c], c))
    groups = [("", everything)]
    names = {0: "Good config", bad: "Bad config"}
    if run.verdict and run.culprits:
        kind = Kind(run.verdict["kind"])
        it = "both" if len(run.culprits) == 2 else "it"
        names.setdefault(guilty, f"Good plus {it}")
        names.setdefault(bad ^ guilty, f"Bad without {it}")
        broken = [c for c in everything if Explanation(kind, run.culprits).breaks(c)]
        without, having = {
            Kind.ONE: ("Without it", "With it"),
            Kind.TOGETHER: ("With one or neither", "With both"),
            Kind.EITHER: ("With neither", "With at least one"),
        }[kind]
        groups = [(without, [c for c in everything if c not in broken]), (having, broken)]
    for c in range(k):
        names.setdefault(1 << c, f"Good plus {split_label(run.labels[c])[1]}")
        names.setdefault(bad ^ 1 << c, f"Bad without {split_label(run.labels[c])[1]}")
    for c in everything:
        names.setdefault(c, mix_name(c, k).capitalize())
    if run.about_crashes:
        return Mixes(groups, names, tally, ("pass", "fail"), ("pass", "fail", "crash", "lost"))
    return Mixes(groups, names, tally, ("pass",), ("pass", "fail"))
