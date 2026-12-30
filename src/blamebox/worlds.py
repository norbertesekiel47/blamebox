"""Simulated regressions with a known cause, several of them built to break the engine's maths.

A `Case` describes a family of worlds and a seed picks one member. The engine never sees anything
here except pass, fail or crash, and a cost.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from blamebox.engine import Trial
from blamebox.explanations import NO_REGRESSION, Explanation, either, one, together

CAUSES = (
    "none",
    "one",
    "together",
    "either",
    "three",
    "three-either",
    "tangled",
    "apart",
    "split",
    "needs",
    "one beside split",
    "one beside needs",
)
"""`apart` is an either-one pair whose members hurt different tasks. `split` is two changes that
need each other: the bad config has both and works, a mix with one of them is broken. `needs` is
the same in one direction: the first breaks the agent without the second, which does no harm."""


@dataclass(frozen=True)
class Case:
    name: str
    cause: str
    changes: int = 8
    tasks: int = 12
    base: float = 1.2
    """How easy the tasks are for the good config, in log-odds. 1.2 is a 77% pass rate."""
    drop: float = 2.0
    """Average drop of a broken config, in log-odds. 2.0 takes a 77% pass rate to 31%."""
    uneven: float = 0.4
    """How much the drop varies between tasks, as a share of the drop."""
    untouched: float = 0.0
    """Share of tasks the regression does not affect at all."""
    only: int = 0
    """If set, the regression hits just this many tasks."""
    lumpy: bool = False
    """Tasks are nearly always passed, nearly always failed or a coin flip, not bell-shaped."""
    second: float = 1.0
    """For `either`: strength of the second change next to the first."""
    adds_up: bool = False
    """For `either`: both together are worse than one alone."""
    helper: float = 0.0
    """Another change that improves the agent by this much, hiding part of the damage."""
    drift: float = 0.0
    """Everything gets easier or harder by this much over the first 200 trials."""
    jump: float = 0.0
    """The same, but all at once at a random moment."""
    budget: int = 1
    """How many times the usual trials this case gets. For cases with few tasks."""
    crash: float = 0.0
    """Share of trials that die for reasons outside the agent."""
    shocks: float = 0.0
    """Share of batches, four trials in a row, that something outside the agent makes harder."""
    shock: float = 0.0
    """By how much, in log-odds. The trials fail and nothing says why, as with a rate limit."""

    def __post_init__(self) -> None:
        if self.cause not in CAUSES:
            raise ValueError(f"unknown cause {self.cause!r}")


@dataclass(kw_only=True)
class World(ABC):
    """Something to run trials in, simulated or real. A method may only call `run_all`."""

    changes: int
    tasks: int
    max_trials: int
    history: list[Trial] = field(default_factory=list)
    tally: dict[int, tuple[int, int]] = field(default_factory=dict)
    """Passes and finished trials so far, per config."""

    @property
    def left(self) -> int:
        return self.max_trials - len(self.history)

    @abstractmethod
    def run_all(self, cells: Sequence[tuple[int, int]]) -> None:
        """Run (config, task) cells. Raises when the budget is gone, so no method can overspend."""

    def record(self, trial: Trial) -> None:
        self.history.append(trial)
        if trial.passed is not None:
            passes, finished = self.tally.get(trial.config, (0, 0))
            self.tally[trial.config] = passes + trial.passed, finished + 1


@dataclass(kw_only=True)
class SimulatedWorld(World):
    """One simulated regression."""

    case: Case
    truth: Explanation | None
    """The right answer, or None when the right answer is to decline."""
    logit: npt.NDArray[np.float64]
    price: npt.NDArray[np.float64]
    rng: np.random.Generator
    shift_sign: float
    jump_at: int
    shocked: npt.NDArray[np.bool_]
    """Which batches are hit."""

    def run_all(self, cells: Sequence[tuple[int, int]]) -> None:
        for config, task in cells:
            self.run(config, task)

    def run(self, config: int, task: int) -> bool | None:
        if self.left <= 0:
            raise OutOfBudget
        order = len(self.history)
        shift = self.case.drift * min(order / 200, 1) + self.case.jump * (order >= self.jump_at)
        logit = self.logit[config, task] + self.shift_sign * shift
        logit -= self.case.shock * self.shocked[order // BATCH]
        chance = 1 / (1 + np.exp(-logit))
        crashed, roll, noise = self.rng.random(), self.rng.random(), self.rng.normal(0, 0.2)
        passed = None if crashed < self.case.crash else bool(roll < chance)
        cost = float(self.price[config, task] * np.exp(noise))
        self.record(Trial(config, task, passed, cost))
        return passed


BATCH = 4


class OutOfBudget(Exception):
    """The trial cap was reached."""


def build(case: Case, seed: int, max_trials: int) -> SimulatedWorld:
    rng = np.random.default_rng((seed, 7919))
    k, n_tasks = case.changes, case.tasks
    picked = [int(c) for c in rng.permutation(k)]
    a, b, c, helper = (*picked, picked[0], picked[0], picked[0])[:4]
    present = ((np.arange(2**k)[:, None] >> np.arange(k)) & 1).astype(bool)

    if case.lumpy:
        base = rng.choice([4.0, 0.3, -2.5], size=n_tasks, p=[0.4, 0.45, 0.15])
    else:
        base = rng.normal(case.base, 1.0, n_tasks)
    drop = np.clip(rng.normal(case.drop, case.uneven * case.drop, n_tasks), 0, None)
    drop *= rng.random(n_tasks) >= case.untouched
    if case.only:
        drop[rng.permutation(n_tasks)[case.only :]] = 0

    has_a, has_b, has_c = present[:, a], present[:, b], present[:, c]
    first, second = 1.0 * has_a, case.second * has_b
    either_strength = first + second if case.adds_up else np.maximum(first, second)
    strength, truth = {
        "none": (np.zeros(2**k), NO_REGRESSION),
        "one": (first, one(a)),
        "together": (1.0 * (has_a & has_b), together(a, b)),
        "either": (either_strength, either(a, b)),
        "three": (1.0 * (has_a & has_b & has_c), None),
        "three-either": (1.0 * (has_a | has_b | has_c), None),
        "tangled": (1.0 * (has_a & (has_b | has_c)), None),
        "apart": (first, either(a, b)),
        "split": (1.0 * (has_a ^ has_b), NO_REGRESSION),
        "needs": (1.0 * (has_a & ~has_b), NO_REGRESSION),
        "one beside split": (1.0 * (has_c | (has_a ^ has_b)), one(c)),
        "one beside needs": (1.0 * (has_c | (has_a & ~has_b)), one(c)),
    }[case.cause]
    logit = base[None, :] - strength[:, None] * drop[None, :]
    if case.cause == "apart":
        logit[:, ::2] = base[::2] - second[:, None] * drop[::2]
    logit += case.helper * present[:, [helper]]

    # One change moves the price of a trial, as swapping the model does.
    pricey = present[:, rng.integers(k)]
    price = 0.1 * np.exp(rng.normal(0, 0.5, n_tasks))[None, :] * np.where(pricey, 3.0, 1.0)[:, None]
    return SimulatedWorld(
        changes=k,
        tasks=n_tasks,
        case=case,
        truth=truth,
        logit=logit,
        price=price,
        max_trials=max_trials,
        rng=np.random.default_rng((seed, 104729)),
        shift_sign=float(rng.choice([-1.0, 1.0])),
        jump_at=int(rng.integers(30, 150)),
        shocked=np.random.default_rng((seed, 611953)).random(max_trials // BATCH + 100)
        < case.shocks,
    )
