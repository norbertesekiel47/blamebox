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

    def describe(self, names: list[str] | None = None) -> str:
        labels = [names[c] if names else f"change {c}" for c in self.changes]
        match self.kind:
            case Kind.NONE:
                return "no regression"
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


def one(change: int) -> Explanation:
    return Explanation(Kind.ONE, (change,))


def together(a: int, b: int) -> Explanation:
    return Explanation(Kind.TOGETHER, (min(a, b), max(a, b)))


def either(a: int, b: int) -> Explanation:
    return Explanation(Kind.EITHER, (min(a, b), max(a, b)))


# How broken the agent is when [neither, only the first, only the second, both] suspects are
# present. The two members of an `either` pair need not be equally harmful, and can add up, so
# that explanation comes in four shapes. The second number is the prior share of each shape.
Shape = tuple[tuple[float, float, float, float], float]
SHAPES: dict[Kind, tuple[Shape, ...]] = {
    Kind.NONE: (((WORKING, WORKING, WORKING, WORKING), 1.0),),
    Kind.ONE: (((WORKING, FULL, WORKING, FULL), 1.0),),
    Kind.TOGETHER: (((WORKING, WORKING, WORKING, FULL), 1.0),),
    Kind.EITHER: (
        ((WORKING, FULL, FULL, FULL), 0.4),
        ((WORKING, FULL, HALF, FULL), 0.2),
        ((WORKING, HALF, FULL, FULL), 0.2),
        ((WORKING, HALF, HALF, FULL), 0.2),
    ),
}


@dataclass(frozen=True)
class Space:
    """Every explanation for k changes, laid out as arrays.

    An explanation owns one or more rows. Each row says how broken every config is: 0, 0.5 or 1.
    `cell[explanation, config]` counts which suspects a config holds: 0 neither, 1 only the
    first, 2 only the second, 3 both. `BIGGER` is always the last explanation.
    """

    explanations: tuple[Explanation, ...]
    owner: npt.NDArray[np.intp]
    strength: npt.NDArray[np.float64]
    share: npt.NDArray[np.float64]
    cell: npt.NDArray[np.intp]
    levels: npt.NDArray[np.float64]
    """`levels[row, cell]`, the shape of each row that belongs to a nameable explanation."""


def _bigger_rows(present: npt.NDArray[np.bool_]) -> Iterator[npt.NDArray[np.bool_]]:
    """All, any, and the tangled mixes of three changes."""
    for trio in combinations(range(present.shape[1]), 3):
        x, y, z = (present[:, c] for c in trio)
        yield x & y & z
        yield x | y | z
        for lead, p, q in ((x, y, z), (y, x, z), (z, x, y)):
            yield lead & (p | q)
            yield lead | (p & q)


@lru_cache(maxsize=16)
def build_space(changes: int) -> Space:
    if not 1 <= changes <= MAX_CHANGES:
        raise ValueError(f"need 1 to {MAX_CHANGES} changes, got {changes}")
    present = ((np.arange(2**changes)[:, None] >> np.arange(changes)) & 1).astype(bool)
    pairs = list(combinations(range(changes), 2))
    named = [
        NO_REGRESSION,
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
    bigger = [row.astype(np.float64) for row in _bigger_rows(present)]
    owner += [len(named)] * len(bigger)
    share += [1 / len(bigger)] * len(bigger) if bigger else []
    return Space(
        explanations=(*named, BIGGER),
        owner=np.array(owner),
        strength=np.array(rows + bigger),
        share=np.array(share),
        cell=cell,
        levels=np.array(levels),
    )
