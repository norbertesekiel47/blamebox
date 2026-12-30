"""The engine must never accuse on weak evidence, and must do its sums right."""

from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pytest

from blamebox.engine import (
    Belief,
    Outcome,
    Settings,
    Trial,
    chance_to_finish,
    choose,
    decide,
    expected_cost,
    infer,
    information,
    next_step,
)
from blamebox.explanations import (
    BIGGER,
    NO_REGRESSION,
    Explanation,
    build_space,
    either,
    one,
    split,
    together,
)
from tests import reference

SMALL = Settings(changes=3, tasks=2, max_trials=100)


def some_history(seed: int, n: int, changes: int, tasks: int, crashes: float = 0.0) -> list[Trial]:
    rng = np.random.default_rng(seed)
    return [
        Trial(
            config=int(rng.integers(2**changes)),
            task=int(rng.integers(tasks)),
            passed=None if rng.random() < crashes else bool(rng.random() < 0.6),
            cost=float(rng.uniform(0.05, 0.5)),
        )
        for _ in range(n)
    ]


def beliefs(history: list[Trial], settings: Settings) -> dict[Explanation, float]:
    found = infer(history, settings).probability
    return dict(zip(build_space(settings.changes).explanations, found.tolist(), strict=True))


def holds(cause: Explanation, config: int) -> bool:
    """Whether a config is broken by this cause, for causes of any size."""
    present = [bool(config >> c & 1) for c in cause.changes]
    if cause.kind == "split":
        return sum(present) == 1
    return any(present) if cause.kind == "either" else bool(present) and all(present)


def search(
    settings: Settings,
    broken: Explanation | Callable[[int, int], bool],
    pass_rates: tuple[float, float] = (1.0, 0.0),
) -> tuple[Outcome, Explanation | None, list[Trial]]:
    """Run the engine against an agent that is broken by one cause, or on (config, task) cells."""
    is_broken = (lambda c, _: holds(broken, c)) if isinstance(broken, Explanation) else broken
    rng = np.random.default_rng(5)
    history: list[Trial] = []
    while True:
        step = next_step(history, settings)
        if step.verdict:
            return step.verdict.outcome, step.verdict.explanation, history
        assert 0 < len(step.launch) <= settings.parallel
        for config, task in step.launch:
            rate = pass_rates[is_broken(config, task)]
            history.append(Trial(config, task, bool(rng.random() < rate)))


# --- The sums, against the slow version ------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
def test_probabilities_match_the_slow_version(seed: int) -> None:
    history = some_history(seed, n=4 * seed, changes=3, tasks=2, crashes=0.2)
    slow = reference.probabilities(history, SMALL)
    assert beliefs(history, SMALL) == pytest.approx(slow, abs=1e-9)


def test_information_matches_the_slow_version() -> None:
    settings = replace(SMALL, difficulty=(-1.0, 1.0, 3.0))
    history = some_history(3, n=10, changes=3, tasks=2)
    fast = information(infer(history, settings), settings)
    for config in range(8):
        for task in range(2):
            slow = reference.information(history, settings, config, task)
            assert fast[config, task] == pytest.approx(slow, abs=1e-9)


@pytest.mark.parametrize("seed", range(4))
def test_the_chance_of_nothing_much_matches_the_slow_version(seed: int) -> None:
    """Up to the bell curve the engine puts in place of the real spread over the tasks."""
    settings = Settings(3, 3, 100, difficulty=(-1.0, 1.0, 3.0), small_drop=0.2)
    history = some_history(seed, n=6 * seed, changes=3, tasks=3)
    slow = reference.nothing_much(history, settings)
    assert infer(history, settings).nothing_much == pytest.approx(slow, abs=0.06)


def test_one_broken_task_is_not_nothing_much() -> None:
    """The average drop is small enough, and yet the config should not be cleared."""
    settings = Settings(3, 3, 100, difficulty=(-1.0, 1.0, 3.0), small_drop=0.4)
    history = [Trial(c, t, not (c and t == 2)) for c in (0, 7) for t in range(3)] * 8
    found = infer(history, settings).nothing_much
    assert found == pytest.approx(reference.nothing_much(history, settings), abs=0.06)
    assert found < 0.3 < 0.9 < infer(history, replace(settings, big_drop=1.0)).nothing_much


# --- Rules that hold for any history ---------------------------------------------------------


@pytest.mark.parametrize("changes", [1, 2, 5, 12])
def test_probabilities_are_probabilities(changes: int) -> None:
    settings = Settings(changes, tasks=4, max_trials=100)
    for seed in range(5):
        belief = infer(some_history(seed, 30, changes, 4), settings)
        assert belief.probability.sum() == pytest.approx(1)
        assert (belief.probability >= 0).all()
        assert (information(belief, settings) >= -1e-9).all()


def test_crashed_trials_never_move_the_probabilities() -> None:
    settings = Settings(changes=5, tasks=4, max_trials=100)
    clean = some_history(1, 30, 5, 4)
    crashed = [Trial(31, task, None) for task in range(4)] * 5
    assert beliefs(clean + crashed, settings) == beliefs(clean, settings)


def test_the_order_results_arrive_in_does_not_matter() -> None:
    settings = Settings(changes=6, tasks=5, max_trials=100)
    history = some_history(2, 40, 6, 5, crashes=0.1)
    shuffled = [history[i] for i in np.random.default_rng(0).permutation(len(history))]
    assert infer(shuffled, settings).probability == pytest.approx(
        infer(history, settings).probability, abs=1e-12
    )
    assert next_step(shuffled, settings) == next_step(history, settings)


def test_renaming_the_changes_renames_the_answer() -> None:
    settings = Settings(changes=4, tasks=3, max_trials=100)
    history = some_history(4, 30, 4, 3)
    new_name = [2, 0, 3, 1]

    def rename(config: int) -> int:
        return sum(1 << new_name[c] for c in range(4) if config >> c & 1)

    before = beliefs(history, settings)
    after = beliefs([replace(t, config=rename(t.config)) for t in history], settings)
    for explanation, probability in before.items():
        moved = tuple(sorted(new_name[c] for c in explanation.changes))
        assert after[replace(explanation, changes=moved)] == pytest.approx(probability, abs=1e-12)


def test_ties_are_broken_by_the_seed_and_nothing_else() -> None:
    """Good always passed and bad always failed, so all eight changes look equally guilty."""
    settings = Settings(changes=8, tasks=6, max_trials=200)
    history = [Trial(c, t, c == 0) for t in range(6) for c in (0, 255)]
    steps = [next_step(history, replace(settings, seed=seed)) for seed in (1, 1, 2, 3, 4)]
    assert steps[0] == steps[1]
    assert len({step.launch for step in steps}) > 1


# --- It finds each kind of cause ---------------------------------------------------------------


@pytest.mark.parametrize(
    "cause",
    [NO_REGRESSION, one(0), one(11), together(2, 9), either(4, 7), together(0, 11), either(0, 1)],
    ids=str,
)
def test_finds_a_plain_cause_among_twelve_changes(cause: Explanation) -> None:
    settings = Settings(changes=12, tasks=8, max_trials=400)
    outcome, explanation, history = search(settings, cause)
    assert explanation == cause
    assert outcome is (Outcome.NO_REGRESSION if cause == NO_REGRESSION else Outcome.NAMED)
    assert len(history) < 120


def test_finds_two_culprits_that_hurt_different_tasks() -> None:
    def broken(config: int, task: int) -> bool:
        return bool(config >> (3 if task % 2 else 6) & 1)

    outcome, explanation, _ = search(Settings(changes=8, tasks=8, max_trials=400), broken)
    assert (outcome, explanation) == (Outcome.NAMED, either(3, 6))


def test_finds_a_culprit_that_breaks_a_single_task() -> None:
    settings = Settings(changes=8, tasks=12, max_trials=400)
    outcome, explanation, _ = search(settings, lambda config, task: task == 7 and config & 4 > 0)
    assert (outcome, explanation) == (Outcome.NAMED, one(2))


def test_more_of_the_same_results_never_make_it_less_sure() -> None:
    settings = Settings(changes=4, tasks=4, max_trials=1000)
    once = [Trial(c, t, not c & 4) for c in range(16) for t in range(4)]
    sure = [beliefs(once * times, settings)[one(2)] for times in (1, 2, 4, 8)]
    assert sure == sorted(sure)
    assert sure[-1] > 0.99


def test_changes_that_need_each_other_are_not_an_accusation() -> None:
    """Good and bad both work, and every mix with just one of the two fails."""
    settings = Settings(changes=4, tasks=4, max_trials=100)
    mixes = [0, 15, 0b0010, 0b0100, 0b0110, 0b1001, 0b1011, 0b1101]
    history = [Trial(c, t, not holds(split(1, 2), c)) for c in mixes for t in range(4)] * 2
    verdict = next_step(history, settings).verdict
    assert verdict is not None
    assert (verdict.outcome, verdict.explanation) == (Outcome.NO_REGRESSION, split(1, 2))


def needs(config: int, first: int, second: int) -> bool:
    """The first change breaks the agent unless the second one is there too."""
    return bool(config >> first & 1) and not config >> second & 1


def test_a_change_that_needs_another_is_not_an_accusation() -> None:
    """The bad config has both and works. The second does no harm alone, unlike the first."""
    settings = Settings(changes=6, tasks=8, max_trials=400)
    assert search(settings, lambda c, _: needs(c, 1, 4), (0.8, 0.1))[0] is Outcome.NO_REGRESSION
    assert search(settings, lambda c, _: needs(c, 4, 1), (0.8, 0.1))[0] is Outcome.NO_REGRESSION
    for first, second in ((1, 4), (4, 1)):
        history = [Trial(c, t, not needs(c, first, second)) for c in range(64) for t in range(2)]
        assert beliefs(history, replace(settings, tasks=2))[split(1, 4)] > 0.9


@pytest.mark.parametrize("both_ways", [False, True])
def test_finds_the_culprit_beside_a_change_that_needs_another(both_ways: bool) -> None:
    """Good plus change 2 is broken too, so it looks as if 2 and 5 each do harm alone."""

    def broken(config: int, task: int) -> bool:
        other = both_ways and needs(config, 3, 2)
        return bool(config >> 5 & 1) or needs(config, 2, 3) or other

    settings = Settings(changes=8, tasks=10, max_trials=400)
    outcome, explanation, _ = search(settings, broken, (0.85, 0.15))
    assert (outcome, explanation) == (Outcome.NAMED, one(5))
    every_mix = [Trial(c, t, not broken(c, t)) for c in range(64) for t in range(2)]
    assert beliefs(every_mix, Settings(changes=6, tasks=2, max_trials=400))[one(5)] > 0.9


@pytest.mark.parametrize("kind", ["together", "either"])
def test_declines_to_name_three_changes(kind: str) -> None:
    trio = Explanation(together(0, 1).kind if kind == "together" else either(0, 1).kind, (1, 4, 6))
    outcome, explanation, _ = search(Settings(changes=8, tasks=8, max_trials=400), trio)
    assert (outcome, explanation) == (Outcome.CANT_TELL, None)


def test_finds_nothing_in_noise() -> None:
    for seed in range(20):
        settings = Settings(changes=8, tasks=6, max_trials=120, seed=seed)
        rng = np.random.default_rng(seed)
        history: list[Trial] = []
        while not (step := next_step(history, settings)).verdict:
            history += [Trial(c, t, bool(rng.random() < 0.6)) for c, t in step.launch]
        assert step.verdict.outcome is not Outcome.NAMED


# --- When it may stop --------------------------------------------------------------------------


def _belief(settings: Settings, leader: Explanation, probability: float, odds: float) -> Belief:
    explanations = build_space(settings.changes).explanations
    p = np.full(len(explanations), (1 - probability) / (len(explanations) - 1))
    p[explanations.index(leader)] = probability
    return Belief(p, np.empty(0), np.empty(0), odds, nothing_much=float(p[0]))


def test_names_nothing_until_it_is_sure() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    assert decide([], _belief(s, one(1), 0.96, 1e6), s) is None
    verdict = decide([], _belief(s, one(1), 0.98, 1e6), s)
    assert verdict is not None
    assert (verdict.outcome, verdict.explanation) == (Outcome.NAMED, one(1))


def looked(settings: Settings, times: int = 2) -> list[Trial]:
    """Good and bad on every task, this often."""
    bad = 2**settings.changes - 1
    return [Trial(c, t, True) for t in range(settings.tasks) for c in (0, bad)] * times


def test_clears_nothing_before_it_has_looked_at_every_task_twice() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    clear = _belief(s, NO_REGRESSION, 0.99, 1)
    assert decide(looked(s)[:-1], clear, s) is None
    assert decide(looked(s), clear, s) is not None
    assert choose(looked(s)[:-1], clear, s) == ((15, 1),)


def test_clearing_a_config_takes_less_than_accusing_one() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    assert decide(looked(s), _belief(s, NO_REGRESSION, 0.89, 1), s) is None
    verdict = decide(looked(s), _belief(s, NO_REGRESSION, 0.91, 1), s)
    assert verdict is not None
    assert verdict.outcome is Outcome.NO_REGRESSION


def test_a_drop_too_small_to_matter_is_no_regression() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    vague = _belief(s, one(1), 0.6, 1e6)
    assert decide(looked(s), vague, s) is None
    verdict = decide(looked(s), replace(vague, nothing_much=0.92), s)
    assert verdict is not None
    assert (verdict.outcome, verdict.probability) == (Outcome.NO_REGRESSION, 0.92)


def test_a_sure_culprit_is_named_even_if_its_drop_is_small() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    verdict = decide(looked(s), replace(_belief(s, one(1), 0.98, 1e6), nothing_much=0.95), s)
    assert verdict is not None
    assert verdict.explanation == one(1)


def test_only_good_and_bad_run_while_nothing_seems_wrong() -> None:
    settings, checked = Settings(changes=6, tasks=6, max_trials=200), 0
    for seed in range(8):
        rng, history = np.random.default_rng(seed), list[Trial]()
        while not (step := next_step(history, settings)).verdict:
            assert step.belief is not None
            if step.belief.probability.argmax() == 0:  # "no regression" comes first in the list
                checked += len(history) >= 12
                assert {config for config, _ in step.launch} <= {0, 63}
            history += [Trial(c, t, bool(rng.random() < 0.8)) for c, t in step.launch]
    assert checked > 20


def test_a_likely_culprit_is_not_named_when_luck_explains_it() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    assert decide([], _belief(s, one(1), 0.98, 19), s) is None


def test_a_cause_too_big_to_name_is_declined() -> None:
    s = Settings(changes=4, tasks=2, max_trials=100)
    verdict = decide([], _belief(s, BIGGER, 0.98, 1e6), s)
    assert verdict is not None
    assert (verdict.outcome, verdict.explanation) == (Outcome.CANT_TELL, None)


@pytest.mark.parametrize("cap", [1, 7, 30, 61])
def test_never_launches_past_the_trial_cap(cap: int) -> None:
    settings = Settings(changes=8, tasks=6, max_trials=cap)
    outcome, _, history = search(settings, NO_REGRESSION, pass_rates=(0.5, 0.5))
    assert len(history) <= cap
    assert outcome is not Outcome.NAMED


def test_stops_when_the_dollars_are_gone() -> None:
    settings = Settings(changes=4, tasks=2, max_trials=100, max_dollars=1.0)
    verdict = next_step([Trial(0, 0, True, cost=1.01)], settings).verdict
    assert verdict is not None
    assert verdict.reason == "dollar budget used up"


# --- Choosing trials ---------------------------------------------------------------------------


def test_prefers_the_cheaper_of_two_equal_tasks() -> None:
    settings = Settings(changes=3, tasks=2, max_trials=100, parallel=1)
    history = [Trial(c, t, c == 0, cost=[4.0, 0.5][t]) for c in (0, 7) for t in (0, 1)] * 2
    [(_, task)] = choose(history, infer(history, settings), settings)
    assert task == 1


def test_learns_that_one_change_makes_trials_dearer() -> None:
    settings = Settings(changes=3, tasks=2, max_trials=100)
    history = [
        Trial(c, t, True, cost=0.1 * (1 + t) * (5 if c & 2 else 1))
        for c in range(8)
        for t in (0, 1)
    ] * 4
    cost = expected_cost(history, settings)
    assert cost[2, 0] / cost[0, 0] == pytest.approx(5, rel=0.2)
    assert cost[0, 1] / cost[0, 0] == pytest.approx(2, rel=0.2)


def test_avoids_a_change_that_keeps_crashing() -> None:
    settings = Settings(changes=3, tasks=2, max_trials=100)
    history = [Trial(c, 0, None if c & 4 else True) for c in range(8)] * 3
    chance = chance_to_finish(history, settings)
    assert (chance[4:] < 0.2).all()
    assert (chance[:4] > 0.95).all()


def test_a_task_the_regression_cannot_touch_teaches_nothing() -> None:
    """Knowing the cause would not help predict a task that passes equally often either way."""
    settings = Settings(changes=3, tasks=1, max_trials=100, drops=(0.0, 1e-9))
    assert information(infer([], settings), settings) == pytest.approx(0, abs=1e-12)


@pytest.mark.parametrize("changes", [0, 13])
def test_refuses_an_unsupported_number_of_changes(changes: int) -> None:
    with pytest.raises(ValueError, match="1 to 12"):
        infer([], Settings(changes, tasks=1, max_trials=1))


def test_refuses_settings_that_make_no_sense() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        Settings(changes=2, tasks=0, max_trials=1)
    with pytest.raises(ValueError, match="priors"):
        Settings(changes=2, tasks=1, max_trials=1, prior_none=0.9, prior_one=0.2)
