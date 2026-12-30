"""The search. Pure functions: the trial history goes in, the next trials or a verdict come out.

How it works, in order:

1. `infer` scores every explanation against the history. A task has an unknown difficulty and an
   unknown drop when the agent is broken, so both are averaged over a grid instead of guessed.
2. `decide` stops the search when one explanation is probable enough, when the bad config is most
   likely about as good as the good one, or when the budget is gone.
3. `choose` picks the trials whose results are expected to separate the explanations most per
   dollar.

Nothing here reads a clock, a file or a global random state. The same history always gives the
same answer, which is also what lets a crashed run resume: replay the history and carry on.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from math import erf
from typing import NamedTuple

import numpy as np
import numpy.typing as npt

from blamebox.explanations import (
    BIGGER,
    FULL,
    HALF,
    NO_REGRESSION,
    WORKING,
    Explanation,
    Kind,
    build_space,
)

Floats = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Trial:
    """One finished trial. `passed` is None when it crashed for reasons outside the agent."""

    config: int
    task: int
    passed: bool | None
    cost: float = 1.0


class Scope(NamedTuple):
    """One way a regression can be spread over the tasks."""

    typical: float
    """The drop on a task it hits, in log-odds. All tasks share it, give or take half."""
    untouched: float
    """Share of tasks it leaves alone."""
    prior: float

    @property
    def narrow(self) -> bool:
        return self.untouched > 0.5


@dataclass(frozen=True)
class Settings:
    changes: int
    tasks: int
    max_trials: int
    max_dollars: float = float("inf")
    parallel: int = 4
    seed: int = 0

    sure: float = 0.97
    """Probability a culprit needs before it is named."""
    sure_nothing: float = 0.9
    """The same for "no regression". Lower, because clearing a bad config by mistake costs less than
    blaming the wrong change."""
    small_drop: float = 0.1
    """What "no regression" means: the average pass rate fell by less than this, if at all, and no
    single task's by more than `big_drop`. Ruling out any drop, however small, takes forever."""
    big_drop: float = 0.5
    looks: int = 2
    """To say "no regression", good and bad must both have run this often on every task. A few good
    results elsewhere say little about a task that nobody looked at."""
    evidence_over_chance: float = 20.0
    """To accuse, the results must also be this many times likelier under some regression than
    under none. It keeps a run of bad luck from turning into an accusation."""

    prior_none: float = 0.2
    prior_one: float = 0.45
    prior_pair: float = 0.25
    prior_split: float = 0.05
    """Two changes that belong together: nothing got worse, but separating them breaks the agent.
    What is left goes to causes of three changes, which are recognised but never named."""

    difficulty: tuple[float, ...] = tuple(np.linspace(-3.5, 5.0, 18))
    difficulty_centre: float = 1.2
    difficulty_spread: float = 2.0
    drops: tuple[float, ...] = (0.0, 0.7, 1.5, 2.5, 4.0, 7.0)
    """Possible drops on one task, in log-odds. Zero is a task the regression does not touch."""
    scopes: tuple[Scope, ...] = (
        Scope(typical=1.0, untouched=0.15, prior=0.27),
        Scope(typical=2.0, untouched=0.15, prior=0.27),
        Scope(typical=4.0, untouched=0.15, prior=0.26),
        Scope(typical=5.0, untouched=0.85, prior=0.2),
    )
    """Small, medium or large on most tasks, or very large on a few."""

    def __post_init__(self) -> None:
        if self.tasks < 1 or self.max_trials < 1 or self.parallel < 1:
            raise ValueError("tasks, max_trials and parallel must be at least 1")
        if self.prior_none + self.prior_split + self.prior_one + self.prior_pair >= 1:
            raise ValueError("priors must leave something for bigger causes")


class Outcome(StrEnum):
    NAMED = "named"
    NO_REGRESSION = "no regression"
    CANT_TELL = "can't tell"


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    explanation: Explanation | None
    probability: float
    reason: str


@dataclass(frozen=True)
class Belief:
    """What the history says about each explanation."""

    probability: Floats
    """Per explanation, in the order of `Space.explanations`."""
    row_probability: Floats
    pass_rate: Floats
    """Expected pass rate per cell, row and task. See `Space` for what a cell is."""
    evidence_over_chance: float
    nothing_much: float
    """Probability that there is no regression, in the sense of `Settings.small_drop`."""


@dataclass(frozen=True)
class Step:
    """Either trials to launch, or a verdict. Never both."""

    launch: tuple[tuple[int, int], ...] = ()
    verdict: Verdict | None = None
    belief: Belief | None = field(default=None, compare=False, repr=False)
    crashes: Belief | None = field(default=None, compare=False, repr=False)
    """The same for "what makes it crash?", while that question picks the trials."""


def _prior(settings: Settings) -> Floats:
    """Prior per explanation. Each size of cause gets its share, split evenly inside."""
    s = settings
    shares = {
        Kind.NONE: s.prior_none,
        Kind.SPLIT: s.prior_split,
        Kind.ONE: s.prior_one,
        Kind.TOGETHER: s.prior_pair / 2,
        Kind.EITHER: s.prior_pair / 2,
        Kind.BIGGER: 1 - s.prior_none - s.prior_split - s.prior_one - s.prior_pair,
    }
    kinds = [e.kind for e in build_space(s.changes).explanations]
    prior = np.array([shares[k] / kinds.count(k) for k in kinds])
    return np.asarray(prior / prior.sum())


LEVELS = (WORKING, HALF, FULL)
NOTHING_WORSE = (Kind.NONE, Kind.SPLIT)


@dataclass(frozen=True)
class _Grid:
    """Every combination of difficulty and drop, flattened into one axis of points.

    `weights[point, scope]` is the prior weight of a point if the regression has that scope,
    which all tasks share. The scopes come twice: as they are, then with no task left alone.
    """

    weights: Floats
    chance: dict[float, Floats]
    """Pass rate at each point for a config that is working, half or fully broken."""


@lru_cache(maxsize=16)
def _grid(settings: Settings) -> _Grid:
    s = settings
    difficulty, drops = np.array(s.difficulty), np.array(s.drops)
    bell = np.exp(-0.5 * ((difficulty - s.difficulty_centre) / s.difficulty_spread) ** 2)
    bell /= bell.sum()
    weights = []
    for typical, untouched in [x[:2] for x in s.scopes] + [(x.typical, 0.0) for x in s.scopes]:
        touched = np.where(drops > 0, np.exp(-0.5 * ((drops - typical) / (0.5 * typical)) ** 2), 0)
        drop_weights = (1 - untouched) * touched / touched.sum() + untouched * (drops == 0)
        weights.append(np.outer(bell, drop_weights).ravel())
    logit = {x: (difficulty[:, None] - x * drops[None, :]).ravel() for x in LEVELS}
    return _Grid(np.array(weights).T, {x: 1 / (1 + np.exp(-logit[x])) for x in LEVELS})


TaskResults = tuple[tuple[int, int, int], ...]
"""What happened on one task: (config, fails, passes), sorted by config."""


class _TaskScore(NamedTuple):
    """How well each row explains one task's results. Every array ends in (row, scope)."""

    fit: Floats
    """Log-likelihood."""
    rates: Floats
    """Pass rate to expect next, per cell."""
    fall: Floats
    """How far a broken config falls here, in points: the chance that it is no more than
    `big_drop`, then, for falls that small, the mean and the mean square."""


@lru_cache(maxsize=128)
def _score_task(results: TaskResults, settings: Settings) -> _TaskScore:
    """Difficulty and the drop on this task are averaged out. Cached, because a new batch only
    changes the tasks it ran on."""
    space, grid = build_space(settings.changes), _grid(settings)
    strength = space.strength
    configs = [config for config, _, _ in results]
    counts = np.array([r[1:] for r in results], dtype=np.float64).reshape(-1, 2)

    # Many rows agree on every config tried so far, so each distinct pattern is scored once. A
    # row's levels are read as the digits of a base 3 number, 38 at a time to fit 64 bits.
    group, first = np.zeros(len(strength), dtype=np.intp), np.zeros(1, dtype=np.intp)
    digits = (2 * strength[:, configs]).astype(np.int64)
    for start in range(0, len(configs), 38):
        part = digits[:, start : start + 38]
        _, code = np.unique(part @ 3 ** np.arange(part.shape[1]), return_inverse=True)
        both = group * (code.max() + 1) + code
        _, first, group = np.unique(both, return_index=True, return_inverse=True)
    level = strength[np.ix_(first, configs)]

    fit = np.zeros((len(first), len(grid.weights)))
    for x in LEVELS:
        fails, passes = ((level == x) @ counts).T
        fit += np.outer(fails, np.log1p(-grid.chance[x])) + np.outer(passes, np.log(grid.chance[x]))
    best = fit.max(1, keepdims=True)
    likelihood = np.exp(fit - best)
    average = likelihood @ grid.weights

    def mean(values: Floats) -> Floats:
        return np.asarray(likelihood @ (grid.weights * values[:, None]) / average)

    by_level = np.array([mean(grid.chance[x]) for x in LEVELS])
    size = grid.chance[WORKING] - grid.chance[FULL]
    fine = (size <= settings.big_drop).astype(np.float64)
    fall = np.array([mean(fine), mean(fine * size), mean(fine * size**2)])
    fall[1:] /= np.maximum(fall[0], 1e-300)
    rows = _TaskScore(
        fit=(np.log(average) + best)[group],
        rates=by_level[(2 * space.levels.T).astype(np.intp), group],
        fall=fall[:, group],
    )
    return _add_apart_rows(rows, space.apart, settings.scopes)


def _add_apart_rows(
    rows: _TaskScore, apart: npt.NDArray[np.intp], scopes: tuple[Scope, ...]
) -> _TaskScore:
    """A pair that hurts different tasks: here it may be the first, the second or both.

    One of them always does. If a task could also be left alone, nothing would ever rule out a
    second culprit that has done no harm so far. So this cannot be a narrow regression either.
    """
    everywhere = _TaskScore(*(x[..., len(scopes) :] for x in rows))
    rows = _TaskScore(*(x[..., : len(scopes)] for x in rows))
    fit = everywhere.fit[apart]
    best = fit.max(1, keepdims=True)
    which = np.exp(fit - best)
    average = which.mean(1)
    which /= which.sum(1, keepdims=True)
    fine = everywhere.fall[0][apart] * which
    falls = (everywhere.fall[1:, apart] * fine).sum(2) / np.maximum(fine.sum(1), 1e-300)
    rates = everywhere.rates[:, apart]
    rates[1:3, :, 1] = rates[2:0:-1, :, 1]  # "only the first" is not the same cell to its second
    total = np.where([scope.narrow for scope in scopes], -np.inf, np.log(average) + best[:, 0])
    return _TaskScore(
        fit=np.concatenate([rows.fit, total]),
        rates=np.concatenate([rows.rates, (rates * which).sum(2)], axis=1),
        fall=np.concatenate([rows.fall, np.concatenate([fine.sum(1)[None], falls])], axis=1),
    )


_erf = np.vectorize(erf, otypes=[np.float64])


def infer(history: Sequence[Trial], settings: Settings) -> Belief:
    """Probability of each explanation, and the pass rates it predicts on each task."""
    s, sp = settings, build_space(settings.changes)
    tally: list[dict[int, list[int]]] = [{} for _ in range(s.tasks)]
    for trial in history:
        if trial.passed is not None:  # a crash says nothing about pass rates
            tally[trial.task].setdefault(trial.config, [0, 0])[int(trial.passed)] += 1
    scores = [
        _score_task(tuple(sorted((c, n[0], n[1]) for c, n in task.items())), s) for task in tally
    ]

    # Tasks are independent once the scope is fixed, so their scores add up. Average over the
    # scope last, then compare rows and add them up per explanation.
    by_scope = np.sum([score.fit for score in scores], axis=0)
    top = by_scope.max(1, keepdims=True)
    scope = np.exp(by_scope - top) * [x.prior for x in s.scopes]
    evidence = np.log(scope.sum(1)) + top[:, 0]
    scope /= scope.sum(1, keepdims=True)
    posterior = evidence + np.log(_prior(s)[sp.owner] * sp.share)
    row_probability = np.exp(posterior - posterior.max())
    row_probability /= row_probability.sum()
    probability = np.bincount(sp.owner, row_probability, minlength=len(sp.explanations))

    pass_rate = np.stack([(score.rates * scope).sum(2) for score in scores], axis=2)
    not_worse = np.array([e.kind in NOTHING_WORSE for e in sp.explanations])
    chance, prior = max(float(probability[not_worse].sum()), 1e-300), s.prior_none + s.prior_split
    odds = (1 - chance) / chance * prior / (1 - prior)

    # The average fall over the tasks is a sum of independent parts, so close to a bell curve.
    fine, mean, square = np.array([score.fall for score in scores]).transpose(1, 0, 2, 3)
    spread = np.sqrt((square - mean**2).sum(0)) / s.tasks
    z = (s.small_drop - mean.mean(0)) / np.maximum(spread, 1e-9)
    small = (fine.prod(0) * (0.5 + 0.5 * _erf(z / np.sqrt(2))) * scope).sum(1)
    small[not_worse[sp.owner]] = 1.0
    return Belief(
        probability=probability,
        row_probability=row_probability,
        pass_rate=pass_rate,
        evidence_over_chance=odds,
        nothing_much=float(row_probability @ small),
    )


def _unseen(history: Sequence[Trial], settings: Settings, looks: int) -> list[tuple[int, int]]:
    """Good and bad on every task that has had fewer than this many trials of it."""
    seen = Counter((t.config, t.task) for t in history)
    sides = (0, 2**settings.changes - 1)
    return [(c, t) for t in range(settings.tasks) for c in sides if seen[c, t] < looks]


def decide(history: Sequence[Trial], belief: Belief, settings: Settings) -> Verdict | None:
    """A verdict if the search is over, None if it should go on."""
    s, explanations = settings, build_space(settings.changes).explanations
    leader = int(belief.probability.argmax())
    probability, explanation = float(belief.probability[leader]), explanations[leader]
    sure = probability >= s.sure and belief.evidence_over_chance >= s.evidence_over_chance
    if sure and explanation == BIGGER:
        reason = "more than two changes are involved"
        return Verdict(Outcome.CANT_TELL, None, probability, reason)
    if sure and explanation.kind not in NOTHING_WORSE:
        return Verdict(Outcome.NAMED, explanation, probability, "sure")
    if belief.nothing_much >= s.sure_nothing and not _unseen(history, s, s.looks):
        found = explanation if explanation.kind is Kind.SPLIT else NO_REGRESSION
        return Verdict(Outcome.NO_REGRESSION, found, belief.nothing_much, "sure")
    if len(history) >= s.max_trials:
        return Verdict(Outcome.CANT_TELL, None, probability, "trial budget used up")
    if sum(t.cost for t in history) >= s.max_dollars:
        return Verdict(Outcome.CANT_TELL, None, probability, "dollar budget used up")
    return None


def _entropy(p: Floats) -> Floats:
    p = np.clip(p, 1e-12, 1 - 1e-12)
    return np.asarray(-(p * np.log(p) + (1 - p) * np.log(1 - p)))


def information(belief: Belief, settings: Settings) -> Floats:
    """Expected information about the cause from one trial, per config (row) and task (column).

    This is the mutual information between the explanation and the pass/fail result: how unsure
    we are about the result overall, minus how unsure we would be if we knew the cause. A task
    that is a coin flip either way scores zero, because knowing the cause would not help.
    """
    sp = build_space(settings.changes)
    passes = np.zeros((sp.strength.shape[1], settings.tasks))
    if_known = np.zeros_like(passes)
    joint_rate = belief.row_probability[:, None] * belief.pass_rate
    share = belief.probability[:, None]

    # Most explanations treat all configs with the same suspects present alike, so there are only
    # four predictions to make for each one.
    plain = np.ones(len(sp.owner), dtype=bool)
    for rows in sp.wide.values():
        plain[rows] = False
    by_cell = np.zeros((4, len(share), settings.tasks))
    for cell in range(4):
        np.add.at(by_cell[cell], sp.owner[plain], joint_rate[cell, plain])
    simple = [i for i in range(len(share)) if i not in sp.wide]
    for cell, joint in enumerate(by_cell[:, simple]):
        holds = (sp.cell[simple] == cell).T.astype(np.float64)
        passes += holds @ joint
        if_known += holds @ (share[simple] * _entropy(joint / np.maximum(share[simple], 1e-300)))

    # The others also have rows in which more changes matter. How the rows of one explanation
    # differ is not worth learning, only which explanation it is.
    for cause, rows in sp.wide.items():
        working, broken = joint_rate[0, rows], joint_rate[3, rows]
        joint = working.sum(0) + sp.strength[rows].T @ (broken - working)
        if cause < len(sp.cell):
            joint += by_cell[sp.cell[cause], cause]
        passes += joint
        if_known += share[cause] * _entropy(joint / max(float(share[cause, 0]), 1e-300))
    return _entropy(passes) - if_known


def expected_cost(history: Sequence[Trial], settings: Settings) -> Floats:
    """Expected dollars per config and task: a ridge fit of log cost on the task and the changes.

    Tasks differ in length and a change such as the model can move the price of every trial.
    """
    s = settings
    present = ((np.arange(2**s.changes)[:, None] >> np.arange(s.changes)) & 1).astype(float)
    priced = [t for t in history if t.cost > 0]
    if not priced:
        return np.ones((2**s.changes, s.tasks))
    y = np.log([t.cost for t in priced])
    x = np.hstack([np.eye(s.tasks)[[t.task for t in priced]], present[[t.config for t in priced]]])
    fit = np.linalg.solve(x.T @ x + np.eye(x.shape[1]), x.T @ (y - y.mean()))
    log_cost = y.mean() + fit[None, : s.tasks] + (present @ fit[s.tasks :])[:, None]
    return np.asarray(np.exp(log_cost))


def chance_to_finish(history: Sequence[Trial], settings: Settings) -> Floats:
    """How likely each config is to run at all, next to the average config.

    A config is taken to be as reliable as its least reliable change. Measuring against the
    average keeps random crashes from counting against every change that was present for one.
    """
    s = settings
    finished = np.array([t.passed is not None for t in history], dtype=np.float64)
    tried = np.array([t.config for t in history], dtype=np.intp)
    average = (finished.sum() + 1) / (len(finished) + 1)
    configs = np.arange(2**s.changes)
    chance = np.ones(2**s.changes)
    for change in range(s.changes):
        with_it = finished[tried >> change & 1 == 1]
        relative = (with_it.sum() + 1) / (len(with_it) + 1) / average
        chance = np.where(configs >> change & 1, np.minimum(chance, relative), chance)
    return chance


def choose(
    history: Sequence[Trial], belief: Belief, settings: Settings
) -> tuple[tuple[int, int], ...]:
    """The next batch: the best config for each task, on the tasks where it is worth most."""
    s = settings
    room = min(s.parallel, s.max_trials - len(history))
    looks = max(s.looks, 1) if belief.nothing_much >= s.sure_nothing else 1
    if unseen := _unseen(history, s, looks):
        return tuple(unseen[:room])
    cost = expected_cost(history, s)
    value = information(belief, s) * chance_to_finish(history, s)[:, None] / cost
    value *= 1 + 1e-6 * np.random.default_rng((s.seed, len(history))).random(value.shape)
    if belief.probability.argmax() == build_space(s.changes).explanations.index(NO_REGRESSION):
        value[1:-1] = 0  # first settle whether anything is wrong at all, with good against bad
    configs = value.argmax(0)
    tasks = np.argsort(-value.max(0))[:room]
    return tuple((int(configs[t]), int(t)) for t in tasks)


def next_step(history: Sequence[Trial], settings: Settings) -> Step:
    """The whole engine in one call: what to do after this history."""
    belief = infer(history, settings)
    verdict = decide(history, belief, settings)
    if verdict:
        return Step(verdict=verdict, belief=belief)
    return Step(launch=choose(history, belief, settings), belief=belief)


__all__ = [
    "Belief",
    "Explanation",
    "Kind",
    "Outcome",
    "Settings",
    "Step",
    "Trial",
    "Verdict",
    "choose",
    "decide",
    "infer",
    "information",
    "next_step",
]
