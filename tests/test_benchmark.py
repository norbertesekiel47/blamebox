"""The benchmark must grade honestly and give every method a fair world."""

import subprocess
from pathlib import Path

import numpy as np
import pytest

from blamebox.engine import Outcome, Verdict
from blamebox.explanations import NO_REGRESSION, Explanation, either, one, together
from blamebox.methods import make
from blamebox.simbench import cap, check_name, goals, grade, load, net, play, provenance, summarise
from blamebox.worlds import CAUSES, Case, OutOfBudget, SimulatedWorld, build

PLAN = load(Path("bench/simulated.toml"))
EASY = {"alpha": 0.05, "correct": False, "controls": 3, "repeats": 3}
CANNOT = {
    ("leave-one-out", "either"),
    ("add-one-in", "together"),
    ("delta debugging", "either"),
    *(("random mixes", cause) for cause in ("one", "together", "either")),
}
"""Causes a design cannot see even with perfect data, or for random mixes only by luck."""


def named(explanation: Explanation) -> Verdict:
    return Verdict(Outcome.NAMED, explanation, 0.99, "")


CANT_TELL = Verdict(Outcome.CANT_TELL, None, 0.5, "")
NOTHING = Verdict(Outcome.NO_REGRESSION, NO_REGRESSION, 0.99, "")


@pytest.mark.parametrize(
    ("verdict", "truth", "expected"),
    [
        (named(one(1)), one(1), "right"),
        (named(one(2)), one(1), "wrong"),
        (named(one(1)), together(1, 2), "half"),
        (named(either(1, 2)), together(1, 2), "wrong"),
        (named(one(1)), NO_REGRESSION, "accused"),
        (named(one(1)), None, "wrong"),
        (NOTHING, NO_REGRESSION, "right"),
        (NOTHING, one(1), "cleared"),
        (NOTHING, None, "cleared"),
        (CANT_TELL, one(1), "undecided"),
        (CANT_TELL, NO_REGRESSION, "undecided"),
        (CANT_TELL, None, "right"),
    ],
)
def test_grades(verdict: Verdict, truth: Explanation | None, expected: str) -> None:
    assert grade(verdict, truth) == expected


def _damage(world: SimulatedWorld, *changes: int) -> float:
    """Average drop against the good config with only these changes present."""
    config = sum(1 << c for c in changes)
    return float((world.logit[0] - world.logit[config]).mean())


@pytest.mark.parametrize("seed", range(5))
def test_worlds_are_broken_the_way_they_say(seed: int) -> None:
    pair = build(Case("t", "together", uneven=0), seed, 10)
    assert pair.truth is not None
    a, b = pair.truth.changes
    assert _damage(pair, a) == _damage(pair, b) == 0
    assert _damage(pair, a, b) == pytest.approx(2)

    pair = build(Case("e", "either", uneven=0, second=0.5), seed, 10)
    assert pair.truth is not None
    a, b = pair.truth.changes
    assert sorted([_damage(pair, a), _damage(pair, b)]) == pytest.approx([1, 2])
    assert _damage(pair, a, b) == pytest.approx(2)

    pair = build(Case("a", "apart", uneven=0), seed, 10)
    assert pair.truth is not None
    a, b = pair.truth.changes
    assert _damage(pair, a) == _damage(pair, b) == pytest.approx(1)  # each on half of the tasks
    assert _damage(pair, a, b) == pytest.approx(2)

    rest = tuple(range(8))
    needed = build(Case("s", "split", uneven=0), seed, 10)
    assert needed.truth == NO_REGRESSION
    assert _damage(needed, *rest) == 0
    assert sorted(_damage(needed, c) for c in rest) == pytest.approx([0] * 6 + [2] * 2)

    needed = build(Case("s", "needs", uneven=0), seed, 10)
    assert needed.truth == NO_REGRESSION
    assert _damage(needed, *rest) == 0
    assert sorted(_damage(needed, c) for c in rest) == pytest.approx([0] * 7 + [2])

    for cause, harmful in (("one beside split", 3), ("one beside needs", 2)):
        beside = build(Case("b", cause, uneven=0), seed, 10)
        assert beside.truth is not None
        [c] = beside.truth.changes
        assert _damage(beside, *rest) == pytest.approx(2)
        assert _damage(beside, *(x for x in rest if x != c)) == 0
        assert sum(_damage(beside, x) > 0 for x in rest) == harmful

    single = build(Case("1", "one", only=1), seed, 10)
    assert np.count_nonzero(np.ptp(single.logit, axis=0)) == 1

    nothing = build(Case("n", "none"), seed, 10)
    assert nothing.truth == NO_REGRESSION
    assert np.ptp(nothing.logit, axis=0).max() == 0

    for cause in ("three", "three-either", "tangled"):
        assert build(Case("x", cause), seed, 10).truth is None


def test_a_world_refuses_to_go_over_budget() -> None:
    world = build(Case("n", "none"), 0, 2)
    world.run(0, 0)
    world.run(0, 1)
    with pytest.raises(OutOfBudget):
        world.run(0, 2)


@pytest.mark.parametrize("cause", ["none", "one", "together", "either"])
@pytest.mark.parametrize(
    "method", [m for m in PLAN.methods if "guess" not in m and "careful" not in m]
)
def test_every_method_solves_the_worlds_it_should(method: str, cause: str) -> None:
    """With a huge drop and plenty of trials each method must do what it is designed to do."""
    if (method.partition(" + ")[0], cause) in CANNOT and "recheck" not in method:
        pytest.skip("outside what this design can see")
    # Adding one change at a time cannot tell "either one is enough" from "one culprit, beside a
    # change that needs another", so that design is never more than 59% sure of a pair.
    options = {"sure": 0.5} if "maths" in method else {} if method == "blamebox" else EASY
    world = build(Case("easy", cause, drop=9.0, uneven=0.1), 11, 960)
    verdict = make(method, options)(world, 11)
    assert grade(verdict, world.truth) == "right", (verdict, world.truth)
    assert len(world.history) <= 960


def test_one_long_search_holds_the_shorter_ones() -> None:
    """`play` reads the small budgets off the run at the largest one. Check it is allowed to."""
    for case in (Case("a", "one"), Case("b", "either", changes=5), Case("c", "none")):
        plan = load(Path("bench/simulated.toml"))
        plan = type(plan)(**{**plan.__dict__, "methods": {"blamebox": {}}, "cases": (case,)})
        for seed in range(3):
            for score in (s for s in play((case, seed), plan) if s.method == "blamebox"):
                world = build(case, seed, cap(case, score.rounds))
                verdict = make("blamebox", {})(world, seed)
                assert score.grade == grade(verdict, world.truth)
                assert score.trials == len(world.history)


def test_declining_scores_nothing_and_mistakes_cost_as_much_as_right_answers_earn() -> None:
    assert [net(g) for g in ("right", "undecided", "half", "wrong", "accused", "cleared")] == [
        1, 0, -1, -1, -1, -1,
    ]  # fmt: skip


def test_goals_catch_a_broken_promise() -> None:
    plan = load(Path("bench/simulated.toml"))
    scores = [s for seed in range(2) for case in plan.cases[:1] for s in play((case, seed), plan)]
    rows = [r for r in summarise(scores) if r["method"] == "blamebox"]
    bad = [{**r, "worlds": 100, "right": 89, "wrong": 11, "half": 0} for r in rows]
    good = [{**r, "worlds": 100, "right": 90, "wrong": 10, "half": 0} for r in rows]
    assert not any(g["met"] for g in goals(bad, plan))
    assert all(g["met"] for g in goals(good, plan))


def test_the_plan_covers_every_kind_of_cause_and_keeps_the_seeds_apart() -> None:
    assert {c.cause for c in PLAN.cases} == set(CAUSES)
    development = load(Path("bench/simulated.toml"), "development")
    assert development.first_seed + development.worlds <= PLAN.first_seed


def test_confirming_backs_a_right_name_and_catches_a_wrong_one() -> None:
    """The cause is a pair that only does harm together. Half of it is no culprit."""
    for seed in range(5):
        world = build(Case("t", "together", drop=8, uneven=0), seed, 1000)
        assert world.truth is not None
        a, b = world.truth.changes
        assert check_name(world, named(world.truth))[0] == "It was"
        assert check_name(world, named(one(a)))[0] == "It was probably"
        innocent = next(c for c in range(world.changes) if c not in (a, b))
        # An innocent change never gets clear, so its check takes every round there is.
        assert check_name(world, named(one(innocent))) == ("It may have been", 6 * 4 * 12)
        assert check_name(world, NOTHING) == ("", 0)


def test_changed_code_is_noted_and_new_results_are_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, result = tmp_path / "engine.py", tmp_path / "bench" / "results" / "simulated.json"
    result.parent.mkdir(parents=True)
    code.write_text("old")
    result.write_text("old")
    monkeypatch.chdir(tmp_path)
    who = ("-c", "user.name=test", "-c", "user.email=test@example.com")
    for args in (("init", "-q"), ("add", "engine.py", "bench"), (*who, "commit", "-qm", "all")):
        subprocess.run(["git", *args], check=True)
    result.write_text("new")
    assert not provenance("blamebox.simbench", code)["uncommitted_changes"]
    code.write_text("new")
    assert provenance("blamebox.simbench", code)["uncommitted_changes"]


def test_a_results_file_names_the_command_as_it_was_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    typed = ["bench/simulated.toml", "--seeds", "development", "--worlds", "2"]
    monkeypatch.setattr("sys.argv", ["simbench.py", *typed])
    command = provenance("blamebox.simbench", Path("bench/simulated.toml"))["command"]
    assert command == f"uv run python -m blamebox.simbench {' '.join(typed)}"
