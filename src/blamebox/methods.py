"""Blamebox and the simpler methods it is compared with, behind one signature.

Each method gets a world it can run trials in and returns a verdict. The fixed designs come in two
versions: scored the usual way with Fisher tests, and scored with Blamebox's own maths. The second
version shows how much of any win comes from choosing trials well rather than from the scoring.
"""

from collections.abc import Callable, Iterable
from dataclasses import replace
from functools import partial
from typing import Any

import numpy as np

from blamebox.engine import Outcome, Settings, Trial, Verdict, decide, infer
from blamebox.explanations import NO_REGRESSION, Explanation, either, one, together
from blamebox.search import search_step
from blamebox.stats import fisher_worse
from blamebox.worlds import OutOfBudget, World

Method = Callable[[World, int], Verdict]


def _named(explanation: Explanation) -> Verdict:
    return Verdict(Outcome.NAMED, explanation, float("nan"), "test passed")


def _cant_tell(reason: str) -> Verdict:
    return Verdict(Outcome.CANT_TELL, None, float("nan"), reason)


NOTHING = Verdict(Outcome.NO_REGRESSION, NO_REGRESSION, float("nan"), "bad is not worse than good")


def settings_for(world: World, seed: int) -> Settings:
    return Settings(world.changes, world.tasks, world.max_trials, seed=seed)


def blamebox(world: World, seed: int, overrides: dict[str, Any] | None = None) -> Verdict:
    settings = replace(settings_for(world, seed), **(overrides or {}))
    while True:
        step = search_step(world.history, settings)
        if step.verdict:
            return step.verdict
        world.run_all(step.launch)


def best_guess(history: list[Trial], settings: Settings) -> Verdict:
    """The leading explanation if it is more likely right than wrong. For when a budget runs out."""
    relaxed = replace(settings, sure=0.5, sure_nothing=0.5, evidence_over_chance=0.0, looks=0)
    return decide(history, infer(history, relaxed), relaxed) or _cant_tell("no clear leader")


# --- Fixed designs: every config in a list runs equally often ---------------------------------


def _run_design(world: World, seed: int, configs: list[int]) -> None:
    """Spend the whole budget evenly, in random order so slow drift hits every config alike."""
    rounds = world.left // (len(configs) * world.tasks)
    cells = [(c, t) for _ in range(rounds) for c in configs for t in range(world.tasks)]
    shuffled = np.random.default_rng((seed, 31)).permutation(len(cells))
    world.run_all([cells[int(index)] for index in shuffled])


def _design(world: World, kind: str, seed: int) -> list[int]:
    bad = 2**world.changes - 1
    if kind == "leave-one-out":
        return [0, bad, *(bad ^ (1 << i) for i in range(world.changes))]
    if kind == "add-one-in":
        return [0, bad, *(1 << i for i in range(world.changes))]
    picks = np.random.default_rng((seed, 37)).permutation(np.arange(1, bad))[: world.changes]
    return [0, bad, *(int(c) for c in picks)]


def _tally(world: World, config: int) -> tuple[int, int]:
    return world.tally.get(config, (0, 0))


def fixed_fisher(world: World, seed: int, kind: str, alpha: float, correct: bool) -> Verdict:
    """Test good against bad, then each single change against its reference config."""
    _run_design(world, seed, _design(world, kind, seed))
    bad = 2**world.changes - 1
    good_tally, bad_tally = _tally(world, 0), _tally(world, bad)
    if fisher_worse(*bad_tally, *good_tally) >= alpha:
        return NOTHING
    level = alpha / world.changes if correct else alpha
    if kind == "leave-one-out":
        p = [fisher_worse(*bad_tally, *_tally(world, bad ^ 1 << i)) for i in range(world.changes)]
    else:
        p = [fisher_worse(*_tally(world, 1 << i), *good_tally) for i in range(world.changes)]
    guilty = [i for i, value in enumerate(p) if value < level]
    if len(guilty) == 1:
        return _named(one(guilty[0]))
    if len(guilty) == 2:
        # Removing either of two fixes it: both are needed. Adding either breaks it: each is enough.
        return _named((together if kind == "leave-one-out" else either)(*guilty))
    return _cant_tell(f"{len(guilty)} changes stood out")


def fixed_settings(world: World, seed: int, overrides: dict[str, Any]) -> Settings:
    """A fixed design has one round of trials at the smallest budget, so one look has to do."""
    return replace(settings_for(world, seed), **{"looks": 1, **overrides})


def fixed_same_maths(world: World, seed: int, kind: str, overrides: dict[str, Any]) -> Verdict:
    """A fixed design scored by `infer`, with its own thresholds for being sure.

    These designs leave some explanations impossible to tell apart however often they repeat.
    Adding one change at a time cannot rule out "A alone, or B and C together", for example. So
    the certainty Blamebox asks for would be out of reach, and they get a tuned one instead.
    """
    _run_design(world, seed, _design(world, kind, seed))
    settings = fixed_settings(world, seed, overrides)
    verdict = decide(world.history, infer(world.history, settings), settings)
    return verdict or _cant_tell("not sure enough")


# --- Delta debugging --------------------------------------------------------------------------


class _Tester:
    """Decides whether a config is broken by repeating it until a Fisher test settles it."""

    def __init__(self, world: World, controls: int, repeats: int, alpha: float) -> None:
        self.world, self.repeats, self.alpha = world, repeats, alpha
        self.bad = 2**world.changes - 1
        self.answers: dict[int, bool] = {}
        each = [(config, task) for task in range(world.tasks) for config in (0, self.bad)]
        world.run_all(each * controls)

    def regression_exists(self) -> bool:
        return fisher_worse(*_tally(self.world, self.bad), *_tally(self.world, 0)) < self.alpha

    def broken(self, changes: Iterable[int]) -> bool:
        config = sum(1 << c for c in changes)
        if config in (0, self.bad):
            return config != 0
        if config not in self.answers:
            self.answers[config] = self._measure(config)
        return self.answers[config]

    def _measure(self, config: int) -> bool:
        world = self.world
        good, bad = _tally(world, 0), _tally(world, self.bad)
        for _ in range(self.repeats):
            world.run_all([(config, task) for task in range(world.tasks)])
            here = _tally(world, config)
            worse_than_good = fisher_worse(*here, *good) < self.alpha
            better_than_bad = fisher_worse(*bad, *here) < self.alpha
            if worse_than_good != better_than_bad:
                return worse_than_good
        rate, good_rate, bad_rate = (p / max(n, 1) for p, n in (here, good, bad))
        return abs(rate - bad_rate) < abs(rate - good_rate)


def _ddmin(suspects: list[int], tester: _Tester) -> list[int]:
    """Zeller's ddmin: the smallest set it can reach that still breaks the agent."""
    pieces = 2
    while len(suspects) >= 2:
        chunks = [[int(s) for s in c] for c in np.array_split(suspects, pieces)]
        smaller = next((c for c in chunks if tester.broken(c)), None)
        if smaller is not None:
            suspects, pieces = smaller, 2
            continue
        rests = [[s for s in suspects if s not in c] for c in chunks]
        rest = next((r for r in rests if tester.broken(r)), None) if pieces > 2 else None
        if rest is not None:
            suspects, pieces = rest, max(pieces - 1, 2)
        elif pieces < len(suspects):
            pieces = min(2 * pieces, len(suspects))
        else:
            break
    return suspects


def delta_debugging(
    world: World, seed: int, controls: int, repeats: int, alpha: float, recheck: bool
) -> Verdict:
    """ddmin over noisy tests. With `recheck`, remove the culprit and look for a second one."""
    try:
        tester = _Tester(world, controls, repeats, alpha)
        if not tester.regression_exists():
            return NOTHING
        everyone = [int(i) for i in np.random.default_rng((seed, 41)).permutation(world.changes)]
        found = _ddmin(everyone, tester)
        if len(found) > 2:
            return _cant_tell("more than two changes left")
        if len(found) == 2:
            return _named(together(*found))
        others = [c for c in everyone if c not in found]
        if recheck and tester.broken(others):
            second = _ddmin(others, tester)
            if len(second) == 1:
                return _named(either(found[0], second[0]))
            return _cant_tell("a second cause bigger than one change")
        return _named(one(found[0]))
    except OutOfBudget:
        return _cant_tell("trial budget used up")


# --- What the benchmark runs ------------------------------------------------------------------

FIXED_KINDS = ("leave-one-out", "add-one-in", "random mixes")


def make(name: str, options: dict[str, Any]) -> Method:
    """A method by the name used in the benchmark file. A careful one only has other settings."""
    name = name.removesuffix(", careful")
    options = {k: tuple(v) if isinstance(v, list) else v for k, v in options.items()}
    if name == "blamebox":
        return partial(blamebox, overrides=options)
    if name.startswith("delta debugging"):
        return partial(
            delta_debugging,
            controls=int(options["controls"]),
            repeats=int(options["repeats"]),
            alpha=float(options["alpha"]),
            recheck=name.endswith("recheck"),
        )
    kind, _, scoring = name.partition(" + ")
    if kind not in FIXED_KINDS:
        raise ValueError(f"unknown method {name!r}")
    if scoring == "our maths":
        return partial(fixed_same_maths, kind=kind, overrides=options)
    return partial(
        fixed_fisher, kind=kind, alpha=float(options["alpha"]), correct=bool(options["correct"])
    )


__all__ = ["Method", "make"]
