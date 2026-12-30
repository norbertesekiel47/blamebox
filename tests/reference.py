"""The engine's maths written the slow, obvious way, straight from the definitions.

It shares nothing with the engine but the settings, so agreement means both are right or both
misread the model in the same way.
"""

from itertools import combinations, product
from math import exp, log, prod

from blamebox.engine import Settings, Trial
from blamebox.explanations import Explanation, Kind, either, one, together


def ways_to_be_broken(settings: Settings) -> list[tuple[Explanation, float, dict[int, float]]]:
    """(explanation, prior, how broken each config is) for every row of the model."""
    s, k = settings, settings.changes
    configs = range(2**k)
    pairs, trios = list(combinations(range(k), 2)), list(combinations(range(k), 3))
    rows = [(Explanation(Kind.NONE), s.prior_none, dict.fromkeys(configs, 0.0))]
    for a in range(k):
        rows.append((one(a), s.prior_one / k, {c: float(c >> a & 1) for c in configs}))
    for a, b in pairs:
        prior = s.prior_pair / 2 / len(pairs)
        both = {c: float((c >> a & 1) and (c >> b & 1)) for c in configs}
        rows.append((together(a, b), prior, both))
        for if_a, if_b, share in ((1, 1, 0.4), (1, 0.5, 0.2), (0.5, 1, 0.2), (0.5, 0.5, 0.2)):
            table = {}
            for c in configs:
                has_a, has_b = c >> a & 1, c >> b & 1
                table[c] = 1.0 if has_a and has_b else if_a if has_a else if_b if has_b else 0.0
            rows.append((either(a, b), prior * share, table))
    for trio in trios:
        prior = (1 - s.prior_none - s.prior_one - s.prior_pair) / len(trios) / 8
        for shape in range(8):
            table = {}
            for c in configs:
                x, y, z = (bool(c >> i & 1) for i in trio)
                table[c] = float(
                    [
                        x and y and z,
                        x or y or z,
                        x and (y or z),
                        x or (y and z),
                        y and (x or z),
                        y or (x and z),
                        z and (x or y),
                        z or (x and y),
                    ][shape]
                )
            rows.append((Explanation(Kind.BIGGER), prior, table))
    return rows


def _normal(x: float, centre: float, spread: float) -> float:
    return exp(-0.5 * ((x - centre) / spread) ** 2)


def _grid(settings: Settings, typical: float) -> list[tuple[float, float, float]]:
    """(difficulty, drop, prior weight) given the typical drop."""
    s = settings
    level = {b: _normal(b, s.difficulty_centre, s.difficulty_spread) for b in s.difficulty}
    size = {e: _normal(e, typical, typical / 2) for e in s.drops if e > 0}
    points = []
    for b, wb in level.items():
        for e in s.drops:
            we = s.untouched if e == 0 else (1 - s.untouched) * size[e] / sum(size.values())
            points.append((b, e, wb / sum(level.values()) * we))
    return points


def _chance(difficulty: float, drop: float, broken: float) -> float:
    return 1 / (1 + exp(-(difficulty - broken * drop)))


def joint(
    history: list[Trial], settings: Settings
) -> list[tuple[Explanation, float, dict[int, float]]]:
    """P(this way of being broken, and exactly these results) for every row."""
    out = []
    for explanation, prior, broken in ways_to_be_broken(settings):
        total = 0.0
        for typical in settings.typical_drops:
            all_tasks = 1.0
            for task in range(settings.tasks):
                over_task = 0.0
                for b, e, weight in _grid(settings, typical):
                    p = weight
                    for t in history:
                        if t.task == task and t.passed is not None:
                            chance = _chance(b, e, broken[t.config])
                            p *= chance if t.passed else 1 - chance
                    over_task += p
                all_tasks *= over_task
            total += all_tasks / len(settings.typical_drops)
        out.append((explanation, prior * total, broken))
    return out


def probabilities(history: list[Trial], settings: Settings) -> dict[Explanation, float]:
    weights: dict[Explanation, float] = {}
    for explanation, weight, _ in joint(history, settings):
        weights[explanation] = weights.get(explanation, 0.0) + weight
    total = sum(weights.values())
    return {e: w / total for e, w in weights.items()}


def _entropy(p: float) -> float:
    return 0.0 if p in (0.0, 1.0) else -(p * log(p) + (1 - p) * log(1 - p))


def information(history: list[Trial], settings: Settings, config: int, task: int) -> float:
    """Expected drop in uncertainty about the explanation from running one more trial."""

    def uncertainty(beliefs: dict[Explanation, float]) -> float:
        return -sum(p * log(p) for p in beliefs.values() if p > 0)

    now = probabilities(history, settings)
    seen = sum(w for _, w, _ in joint(history, settings))
    expected = 0.0
    for passed in (True, False):
        longer = [*history, Trial(config, task, passed)]
        chance = sum(w for _, w, _ in joint(longer, settings)) / seen
        expected += chance * uncertainty(probabilities(longer, settings))
    return uncertainty(now) - expected


def nothing_much(history: list[Trial], settings: Settings) -> float:
    """Probability that good beats bad by less than `small_drop`, going through every case."""
    small = everything = 0.0
    bad = 2**settings.changes - 1
    for _, prior, broken in ways_to_be_broken(settings):
        for typical in settings.typical_drops:
            tasks = []
            for task in range(settings.tasks):
                points = []
                for b, e, weight in _grid(settings, typical):
                    for t in history:
                        if t.task == task and t.passed is not None:
                            chance = _chance(b, e, broken[t.config])
                            weight *= chance if t.passed else 1 - chance
                    points.append((weight, _chance(b, e, 0) - _chance(b, e, broken[bad])))
                tasks.append(points)
            for case in product(*tasks):
                weight = prior * prod(w for w, _ in case)
                everything += weight
                small += weight * (sum(fall for _, fall in case) / len(case) < settings.small_drop)
    return small / everything
