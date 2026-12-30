"""The engine's maths written the slow, obvious way, straight from the definitions.

It shares nothing with the engine but the settings, so agreement means both are right or both
misread the model in the same way.
"""

from itertools import combinations, product
from math import exp, log, prod

from blamebox.engine import Scope, Settings, Trial
from blamebox.explanations import Explanation, Kind, either, one, split, together

Tables = list[dict[int, float]]
"""How broken each config is. When there are several, each task follows one of them at random."""


def ways_to_be_broken(settings: Settings) -> list[tuple[Explanation, float, Tables]]:
    """(explanation, prior, how broken each config is) for every row of the model."""
    s, k = settings, settings.changes
    configs = range(2**k)
    pairs, trios = list(combinations(range(k), 2)), list(combinations(range(k), 3))
    has = [{c: float(c >> a & 1) for c in configs} for a in range(k)]
    rows = [(Explanation(Kind.NONE), s.prior_none, [dict.fromkeys(configs, 0.0)])]
    for a in range(k):
        others = [(b, c) for b in range(k) for c in range(k) if a not in (b, c) and b != c]
        rows.append((one(a), s.prior_one / k * (0.92 if others else 1), [has[a]]))
        for b, c in others:  # b breaks without c, or each breaks without the other
            needs = {m: float((m >> a & 1) or (m >> b & 1 and not m >> c & 1)) for m in configs}
            both = {m: float((m >> a & 1) or (m >> b & 1) != (m >> c & 1)) for m in configs}
            prior = s.prior_one / k * 0.08 / len(others) / 3
            rows += [(one(a), 2 * prior, [needs]), (one(a), prior, [both])]
    for a, b in pairs:
        prior = s.prior_pair / 2 / len(pairs)
        both = {c: float((c >> a & 1) and (c >> b & 1)) for c in configs}
        rows.append((together(a, b), prior, [both]))
        prior = s.prior_split / len(pairs) / 3
        just_one = {c: float((c >> a & 1) != (c >> b & 1)) for c in configs}
        only_a = {c: float((c >> a & 1) and not (c >> b & 1)) for c in configs}
        only_b = {c: float((c >> b & 1) and not (c >> a & 1)) for c in configs}
        rows += [(split(a, b), prior, [table]) for table in (just_one, only_a, only_b)]
        prior = s.prior_pair / 2 / len(pairs)
        at_least_one = {c: float((c >> a & 1) or (c >> b & 1)) for c in configs}
        rows.append((either(a, b), prior * 0.3, [has[a], has[b], at_least_one]))
        for if_a, if_b, share in ((1, 1, 0.4), (1, 0.5, 0.2), (0.5, 1, 0.2), (0.5, 0.5, 0.2)):
            table = {}
            for c in configs:
                has_a, has_b = c >> a & 1, c >> b & 1
                table[c] = 1.0 if has_a and has_b else if_a if has_a else if_b if has_b else 0.0
            rows.append((either(a, b), prior * 0.7 * share, [table]))
    for trio in trios:
        named = s.prior_none + s.prior_split + s.prior_one + s.prior_pair
        prior = (1 - named) / len(trios) / 8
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
            rows.append((Explanation(Kind.BIGGER), prior, [table]))
    return rows


def _normal(x: float, centre: float, spread: float) -> float:
    return exp(-0.5 * ((x - centre) / spread) ** 2)


def _grid(settings: Settings, scope: Scope) -> list[tuple[float, float, float]]:
    """(difficulty, drop, prior weight) given how the regression is spread."""
    s, (typical, untouched, _) = settings, scope
    level = {b: _normal(b, s.difficulty_centre, s.difficulty_spread) for b in s.difficulty}
    size = {e: _normal(e, typical, typical / 2) for e in s.drops if e > 0}
    points = []
    for b, wb in level.items():
        for e in s.drops:
            we = untouched if e == 0 else (1 - untouched) * size[e] / sum(size.values())
            points.append((b, e, wb / sum(level.values()) * we))
    return points


def _chance(difficulty: float, drop: float, broken: float) -> float:
    return 1 / (1 + exp(-(difficulty - broken * drop)))


def _task_cases(
    history: list[Trial], settings: Settings, scope: Scope, tables: Tables, task: int
) -> list[tuple[float, float]]:
    """(joint probability with this task's results, fall of the bad config) for every case."""
    cases, bad = [], 2**settings.changes - 1
    if len(tables) > 1:
        scope = scope._replace(untouched=0.0)
    for broken in tables:
        for b, e, weight in _grid(settings, scope):
            p = weight / len(tables)
            for t in history:
                if t.task == task and t.passed is not None:
                    chance = _chance(b, e, broken[t.config])
                    p *= chance if t.passed else 1 - chance
            cases.append((p, _chance(b, e, 0) - _chance(b, e, broken[bad])))
    return cases


def joint(history: list[Trial], settings: Settings) -> list[tuple[Explanation, float]]:
    """P(this way of being broken, and exactly these results) for every row."""
    out = []
    for explanation, prior, tables in ways_to_be_broken(settings):
        total = 0.0
        for scope in settings.scopes:
            if len(tables) > 1 and scope.narrow:
                continue
            all_tasks = 1.0
            for task in range(settings.tasks):
                cases = _task_cases(history, settings, scope, tables, task)
                all_tasks *= sum(p for p, _ in cases)
            total += all_tasks * scope.prior
        out.append((explanation, prior * total))
    return out


def probabilities(history: list[Trial], settings: Settings) -> dict[Explanation, float]:
    weights: dict[Explanation, float] = {}
    for explanation, weight in joint(history, settings):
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
    seen = sum(w for _, w in joint(history, settings))
    expected = 0.0
    for passed in (True, False):
        longer = [*history, Trial(config, task, passed)]
        chance = sum(w for _, w in joint(longer, settings)) / seen
        expected += chance * uncertainty(probabilities(longer, settings))
    return uncertainty(now) - expected


def nothing_much(history: list[Trial], settings: Settings) -> float:
    """Probability of no regression to speak of, going through every case: good beats bad by less
    than `small_drop` on average, and by no more than `big_drop` on any task."""
    s, small, everything = settings, 0.0, 0.0
    for _, prior, tables in ways_to_be_broken(settings):
        for scope in settings.scopes:
            if len(tables) > 1 and scope.narrow:
                continue
            tasks = [_task_cases(history, s, scope, tables, task) for task in range(s.tasks)]
            for case in product(*tasks):
                weight = prior * scope.prior * prod(p for p, _ in case)
                falls = [fall for _, fall in case]
                fine = sum(falls) / len(falls) < s.small_drop and max(falls) <= s.big_drop
                everything += weight
                small += weight * fine
    return small / everything
