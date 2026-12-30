"""What could have caused a regression, and how broken each explanation says a mixed config is.

A config is an integer bitmask: bit i set means change i is taken from the bad side. So 0 is the
good config, 2**k - 1 is the bad one, and everything between is a mix of the two.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from itertools import combinations

import numpy as np
import numpy.typing as npt

MAX_CHANGES = 12
FULL, HALF, WORKING = 1.0, 0.5, 0.0


class Kind(StrEnum):
    NONE = "none"
    SPLIT = "split"
    ONE = "one"
    TOGETHER = "together"
    EITHER = "either"
    BIGGER = "bigger"


@dataclass(frozen=True, order=True)
class Explanation:
    """A cause Blamebox can report. `BIGGER` stands for every cause of three changes at once."""

    kind: Kind
    changes: tuple[int, ...] = ()

    @property
    def nameable(self) -> bool:
        return self.kind is not Kind.BIGGER

    def breaks(self, config: int) -> bool:
        """Whether a config is broken if this is the cause. A bigger cause does not say."""
        present = [bool(config >> c & 1) for c in self.changes]
        match self.kind:
            case Kind.SPLIT:
                return present[0] != present[1]
            case Kind.EITHER:
                return any(present)
            case _:
                return bool(present) and all(present)

    def describe(self, names: list[str] | None = None) -> str:
        labels = [names[c] if names else f"change {c}" for c in self.changes]
        match self.kind:
            case Kind.NONE:
                return "no regression"
            case Kind.SPLIT:
                return " and ".join(labels) + " need each other, and nothing got worse"
            case Kind.ONE:
                return labels[0]
            case Kind.TOGETHER:
                return " and ".join(labels) + ", only together"
            case Kind.EITHER:
                return "either " + " or ".join(labels) + ", each does harm alone"
            case Kind.BIGGER:
                return "something involving more than two changes"


NO_REGRESSION = Explanation(Kind.NONE)
BIGGER = Explanation(Kind.BIGGER)


def split(a: int, b: int) -> Explanation:
    """Two changes that work together and break when separated. The bad config itself is fine."""
    return Explanation(Kind.SPLIT, (min(a, b), max(a, b)))


def one(change: int) -> Explanation:
    return Explanation(Kind.ONE, (change,))


def together(a: int, b: int) -> Explanation:
    return Explanation(Kind.TOGETHER, (min(a, b), max(a, b)))


def either(a: int, b: int) -> Explanation:
    return Explanation(Kind.EITHER, (min(a, b), max(a, b)))


# How broken the agent is when [neither, only the first, only the second, both] suspects are
# present. The two members of an `either` pair need not be equally harmful, and can add up, so
# that explanation comes in four shapes, and a fifth that `Space.apart` describes. The second
# number is the prior share of each shape.
Shape = tuple[tuple[float, float, float, float], float]
SHAPES: dict[Kind, tuple[Shape, ...]] = {
    Kind.NONE: (((WORKING, WORKING, WORKING, WORKING), 1.0),),
    Kind.SPLIT: (((WORKING, FULL, FULL, WORKING), 1.0),),
    Kind.ONE: (((WORKING, FULL, WORKING, FULL), 1.0),),
    Kind.TOGETHER: (((WORKING, WORKING, WORKING, FULL), 1.0),),
    Kind.EITHER: (
        ((WORKING, FULL, FULL, FULL), 0.28),
        ((WORKING, FULL, HALF, FULL), 0.14),
        ((WORKING, HALF, FULL, FULL), 0.14),
        ((WORKING, HALF, HALF, FULL), 0.14),
    ),
}
APART = 0.3
"""Prior share of an `either` pair whose members do harm on different tasks."""


@dataclass(frozen=True)
class Space:
    """Every explanation for k changes, laid out as arrays.

    An explanation owns one or more rows. `cell[explanation, config]` says which suspects a
    config holds: 0 neither, 1 only the first, 2 only the second, 3 both. `BIGGER` is always the
    last explanation.
    """

    explanations: tuple[Explanation, ...]
    owner: npt.NDArray[np.intp]
    share: npt.NDArray[np.float64]
    cell: npt.NDArray[np.intp]
    strength: npt.NDArray[np.float64]
    """`strength[row, config]`: how broken a row says every config is, 0, 0.5 or 1."""
    levels: npt.NDArray[np.float64]
    """`levels[row, cell]`: the same per cell. A bigger cause only uses the first and last cell,
    for a config that works and one that is broken."""
    apart: npt.NDArray[np.intp]
    """Three rows for each pair: only the first does harm, only the second, both equally. An
    `either` pair can hurt different tasks, so its last row takes a blend of these three on every
    task, and leaves no task alone. Those rows come after all others, one per pair, and have no
    single strength."""


def _bigger_rows(present: npt.NDArray[np.bool_]) -> Iterator[npt.NDArray[np.bool_]]:
    """All, any, the tangled mixes of three changes, and one culprit beside a split pair."""
    for trio in combinations(range(present.shape[1]), 3):
        x, y, z = (present[:, c] for c in trio)
        yield x & y & z
        yield x | y | z
        for lead, p, q in ((x, y, z), (y, x, z), (z, x, y)):
            yield lead & (p | q)
            yield lead | (p & q)
            yield lead | (p ^ q)


def involved(probability: npt.NDArray[np.float64], changes: int) -> npt.NDArray[np.float64]:
    """The chance of each change to be part of the cause, alone or with another."""
    causes = build_space(changes).explanations
    part = np.array([[c in cause.changes for cause in causes] for c in range(changes)], float)
    chances: npt.NDArray[np.float64] = part @ probability
    return chances


@lru_cache(maxsize=16)
def build_space(changes: int) -> Space:
    if not 1 <= changes <= MAX_CHANGES:
        raise ValueError(f"need 1 to {MAX_CHANGES} changes, got {changes}")
    present = ((np.arange(2**changes)[:, None] >> np.arange(changes)) & 1).astype(bool)
    pairs = list(combinations(range(changes), 2))
    named = [
        NO_REGRESSION,
        *(split(a, b) for a, b in pairs),
        *(one(c) for c in range(changes)),
        *(together(a, b) for a, b in pairs),
        *(either(a, b) for a, b in pairs),
    ]
    owner, rows, share, levels = [], [], [], []
    cell = np.zeros((len(named), 2**changes), dtype=np.intp)
    for index, explanation in enumerate(named):
        for position, change in enumerate(explanation.changes):
            cell[index] += present[:, change] * (position + 1)
        for shape, prior in SHAPES[explanation.kind]:
            owner.append(index)
            rows.append(np.array(shape)[cell[index]])
            share.append(prior)
            levels.append(shape)
    first_row = {explanation: owner.index(index) for index, explanation in enumerate(named)}
    apart = [[first_row[e] for e in (one(a), one(b), either(a, b))] for a, b in pairs]
    bigger = [row.astype(np.float64) for row in _bigger_rows(present)]
    owner += [len(named)] * len(bigger) + [named.index(either(a, b)) for a, b in pairs]
    share += [1 / len(bigger) for _ in bigger] + [APART] * len(pairs)
    levels += [(WORKING, WORKING, WORKING, FULL)] * len(bigger)
    return Space(
        explanations=(*named, BIGGER),
        owner=np.array(owner),
        share=np.array(share),
        cell=cell,
        strength=np.array(rows + bigger),
        levels=np.array(levels),
        apart=np.array(apart, dtype=np.intp).reshape(-1, 3),
    )
