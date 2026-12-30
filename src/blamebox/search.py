"""The two things a run does: search for the culprit, then confirm it with fresh trials."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from blamebox.engine import (
    Belief,
    Outcome,
    Settings,
    Step,
    Trial,
    Verdict,
    choose,
    decide,
    infer,
    next_step,
)
from blamebox.explanations import NO_REGRESSION, Explanation, Kind, build_space, involved
from blamebox.runner import Runner
from blamebox.stats import LOOKS, difference, fisher_worse

CRASHES = "with it the agent crashes instead of finishing"

NOTHING_MUCH = (
    f"if the bad config is worse at all, then by less than {100 * Settings.small_drop:.0f} points "
    f"on average over the tasks, and by no more than {100 * Settings.big_drop:.0f} on any of them"
)
NEED_EACH_OTHER = (
    "{} and {} belong together: with only one of them, the agent can break. Move both or neither"
)

ONLY_HERE = (
    "In the search only {} got worse. The check spreads its trials over all tasks, so it can miss "
    "that. To be sure, run again with a task folder that holds nothing else."
)


def raise_it(reason: str, limits: dict[str, Any], tasks: int) -> str:
    """How to carry on after a limit ended the search. Empty if that is not why it ended."""
    trials, dollars = limits["max_trials"], limits["max_dollars"]
    kept = kept_for_check(tasks, limits["confirm_repeats"])
    if reason == "trial budget used up":
        more = f"--max-trials {2 * trials}"
        share = f"The search could use {trials - kept} of the {trials} trials"
    elif reason == "dollar budget used up":
        more = f"--max-dollars {2 * dollars:g}"
        saved = kept * limits["dollars_per_trial"]
        share = f"The search could use ${dollars - saved:.2f} of the ${dollars:.2f}"
    else:
        return ""
    return (
        f"{share}. The rest is kept to check a culprit. To carry on, run the same command with a "
        f"higher limit, such as {more}. Trials that already ran are not paid for again."
    )


def sentence(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}."


def counted(n: int, thing: str) -> str:
    return f"{n:,} {thing}{'' if n == 1 else 's'}"


def chance(p: float) -> str:
    """Never 0% or 100%. No number of trials makes the search that sure."""
    return ">99%" if p > 0.99 else "<1%" if p < 0.01 else f"{100 * p:.0f}%"


def likeliest(belief: Belief, labels: list[str]) -> str:
    """The changes to look at while nothing is blamed: at most three, each with a fair chance."""
    chances = involved(belief.probability, len(labels))
    order = sorted(range(len(labels)), key=lambda c: -round(float(chances[c]), 2))
    named = [f"{labels[c]} ({chance(chances[c])})" for c in order[:3] if chances[c] >= 0.25]
    if not named:
        return "no change stands out"
    listed = " and ".join(filter(None, [", ".join(named[:-1]), named[-1]]))
    return f"the likeliest to be involved: {listed}"


GIVE_UP_AFTER = 8
"""Stop if this many trials crashed and none finished: the setup is broken, not the agent."""


def crash_step(history: list[Trial], settings: Settings) -> Step | None:
    """What to do about crashes: name the change that causes them, or run trials to find it.

    The same question as the main one, with "it ran" in place of "it passed". The main search
    learns nothing from a crash, so while this question is open it also picks the trials.
    Otherwise the search would try a config that never starts until the budget is gone. A few
    random crashes name no change here, for the reason a few failed tasks do not.
    """
    if sum(t.passed is None for t in history) < 3:
        return None
    ran = [replace(t, passed=t.passed is not None) for t in history]
    belief = infer(ran, settings)
    verdict = decide(ran, belief, replace(settings, max_trials=10**9, max_dollars=float("inf")))
    if verdict:
        if verdict.outcome is not Outcome.NAMED:
            return None
        return Step(verdict=replace(verdict, reason=CRASHES), belief=belief)
    leader = build_space(settings.changes).explanations[int(belief.probability.argmax())]
    if leader == NO_REGRESSION:
        return None
    return Step(launch=choose(ran, belief, settings), belief=belief)


def search_step(history: list[Trial], settings: Settings) -> Step:
    """The next batch or the verdict. Everything that can end a search, apart from hard caps."""
    step = next_step(history, settings)
    crash = crash_step(history, settings)
    if crash and crash.verdict:
        return replace(step, launch=(), verdict=crash.verdict, crashes=crash.belief)
    if len(history) >= GIVE_UP_AFTER and all(t.passed is None for t in history):
        reason = "every trial crashed, with the good config too. See the exceptions"
        return replace(step, launch=(), verdict=Verdict(Outcome.CANT_TELL, None, 0.0, reason))
    if crash and not step.verdict:
        return replace(step, launch=crash.launch, crashes=crash.belief)
    return step


async def search(
    runner: Runner,
    settings: Settings,
    on_step: Callable[[list[Trial], Step], None] = lambda history, step: None,
) -> tuple[Verdict, list[Trial]]:
    history: list[Trial] = []
    while True:
        step = search_step(history, settings)
        belief = step.belief or infer(history, settings)
        on_step(history, step)
        if step.verdict:
            return step.verdict, history
        trials = await runner.batch("search", step.launch)
        if not trials:
            reason = runner.stopped or "budget used up"
            top = float(belief.probability.max())
            return Verdict(Outcome.CANT_TELL, None, top, reason), history
        history += trials


@dataclass(frozen=True)
class Comparison:
    """Pass rates of two configs, the better one first if the verdict is right."""

    question: str
    healthy: tuple[int, int]
    """Passes and finished trials."""
    harmed: tuple[int, int]
    looks: int = 1
    """How many times this comparison may be looked at before it ends. More make it stricter."""

    @property
    def drop(self) -> tuple[float, float, float]:
        """How much lower the second pass rate is, with a 95% interval that allows for the looks."""
        return difference(*self.harmed, *self.healthy, LOOKS[self.looks - 1])

    @property
    def holds(self) -> bool:
        return self.drop[1] > 0


class Standing(StrEnum):
    """What the fresh trials made of the culprit. The value opens the sentence that names it."""

    CONFIRMED = "It was"
    NOT_ALONE = "Part of it was"
    HALF = "It was probably"
    OPEN = "It may have been"


def blamed(kind: Kind, names: Sequence[str]) -> str:
    """The culprit as the page and the terminal name it, after one of the openings above."""
    return {
        Kind.ONE: "{0}",
        Kind.TOGETHER: "{0} and {1}, together",
        Kind.EITHER: "{0}, and also {1}",
    }[kind].format(*(f"the {name}" for name in names))


@dataclass(frozen=True)
class Confirmation:
    adding: Comparison
    """good, against good plus the culprit"""
    removing: Comparison
    """bad minus the culprit, against bad"""
    leftover: Comparison
    """good, against bad minus the culprit. Alike, unless something else is broken too."""
    cut_short: str = ""

    @property
    def standing(self) -> Standing:
        if self.adding.holds and self.leftover.holds:
            return Standing.NOT_ALONE
        if self.adding.holds and self.removing.holds:
            return Standing.CONFIRMED
        return Standing.HALF if self.adding.holds or self.removing.holds else Standing.OPEN

    @property
    def settled(self) -> bool:
        """Whether more trials are not needed: the culprit is confirmed, or it is not alone."""
        return self.standing in (Standing.CONFIRMED, Standing.NOT_ALONE)

    @property
    def result(self) -> str:
        if self.standing is Standing.NOT_ALONE:
            return (
                "partly confirmed: it does harm, but without it the bad config is still clearly "
                "worse than the good one. Something else is broken too. Repair this one in the bad "
                "config and run again to find it"
            )
        if self.standing is Standing.CONFIRMED:
            return "confirmed"
        if self.adding.holds:
            return (
                "partly confirmed: it breaks the good config, but removing it did not clearly "
                "repair the bad one. That may take more trials"
            )
        if self.removing.holds:
            return (
                "partly confirmed: removing it repairs the bad config, but adding it did not "
                "clearly break the good one. It may need another change, or it takes more trials"
            )
        return "not confirmed: neither comparison shows a clear drop"


def confirmation_arms(explanation: Explanation, changes: int) -> tuple[int, int, int, int]:
    """good, good plus culprit, bad, bad minus culprit."""
    bad = 2**changes - 1
    culprit = sum(1 << c for c in explanation.changes)
    return 0, culprit, bad, bad ^ culprit


MOST_ROUNDS = len(LOOKS)
KEPT_ROUNDS = 2
"""The search leaves room for this much of the check. The rest comes from what it did not use."""


def confirmation_size(tasks: int, rounds: int) -> int:
    """A round is the four configs, once on every task."""
    return 4 * tasks * rounds


def kept_for_check(tasks: int, most_rounds: int) -> int:
    return confirmation_size(tasks, min(most_rounds, KEPT_ROUNDS))


def compare_arms(
    trials: list[Trial], explanation: Explanation, changes: int, looks: int
) -> Confirmation:
    good, harmed, bad, repaired = confirmation_arms(explanation, changes)

    def tally(config: int) -> tuple[int, int]:
        results = [t.passed for t in trials if t.config == config and t.passed is not None]
        return sum(results), len(results)

    return Confirmation(
        adding=Comparison("good, against good plus the culprit", tally(good), tally(harmed), looks),
        removing=Comparison(
            "bad minus the culprit, against bad", tally(repaired), tally(bad), looks
        ),
        leftover=Comparison(
            "good, against bad minus the culprit", tally(good), tally(repaired), looks
        ),
    )


async def confirm(
    runner: Runner, explanation: Explanation, settings: Settings, most_rounds: int
) -> Confirmation:
    """Test the culprit on trials the search never saw, until the answer is clear.

    The search picked its culprit because the results looked bad for it, so those results
    overstate the drop. Only fresh trials give an honest size.
    """
    arms = confirmation_arms(explanation, settings.changes)
    cells = [(c, t) for t in range(settings.tasks) for c in arms]
    trials: list[Trial] = []
    while True:
        for start in range(0, len(cells), settings.parallel):
            trials += await runner.batch("confirm", cells[start : start + settings.parallel])
            if runner.stopped:
                break
        found = compare_arms(trials, explanation, settings.changes, most_rounds)
        if found.settled or len(trials) >= most_rounds * len(cells):
            return found
        if runner.stopped:
            why = runner.stopped.replace("budget", "budget was")
            return replace(found, cut_short=f"the {why} after {len(trials)} trials of this check")


def hardest_hit(history: list[Trial], culprit: Explanation, tasks: int) -> list[int]:
    """The tasks where the search saw the damage, if it saw none in the others.

    The check spreads its trials over all tasks, so it can miss a culprit that breaks one task and
    leaves the rest alone. Then these are the tasks to look at.
    """

    def luck(where: Collection[int]) -> float:
        """The chance of a drop like the one on these tasks if the culprit did nothing there."""
        counts = []
        for broken in (True, False):
            here = (t for t in history if t.task in where and culprit.breaks(t.config) is broken)
            results = [t.passed for t in here if t.passed is not None]
            counts += [sum(results), len(results)]
        return fisher_worse(*counts)

    hit = [task for task in range(tasks) if luck([task]) < 0.01]
    others = [task for task in range(tasks) if task not in hit]
    return hit if len(hit) <= tasks / 4 and luck(others) > 0.2 else []
