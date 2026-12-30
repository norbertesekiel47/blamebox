"""Money and crashes: the runner must never overspend, lose a result or pay for one twice."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from harbor.models.trial.error_policy import policy_for

from blamebox.config import ConfigError
from blamebox.engine import Outcome, Settings, Trial
from blamebox.explanations import Explanation, either, one, together
from blamebox.harbor_trials import read_result
from blamebox.runner import Budget, Launch, Log, Runner, Task, find_tasks, read_log
from blamebox.runner import Outcome as Ended
from blamebox.search import CRASHES, compare_arms, confirm, confirmation_arms, search

TASKS = tuple(Task(f"task{i}", Path(f"task{i}"), f"content{i}") for i in range(4))
SETTINGS = Settings(changes=4, tasks=4, max_trials=200)


class PowerCut(BaseException):
    pass


class Agent:
    """Stands in for Harbor: broken by change 2, never started by configs in `wont_start`."""

    def __init__(self, cost: float | None = 0.1, die_after: int | None = None) -> None:
        self.cost, self.die_after = cost, die_after
        self.ran: list[Launch] = []
        self.running = self.most_at_once = 0
        self.wont_start = 0

    async def __call__(self, launch: Launch) -> Ended:
        if self.die_after is not None and len(self.ran) >= self.die_after:
            raise PowerCut
        self.ran.append(launch)
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        await asyncio.sleep(0)
        self.running -= 1
        if launch.config & self.wont_start:
            return Ended(None, self.cost, ("RuntimeError",))
        return Ended(not launch.config >> 2 & 1, self.cost)


def make(
    folder: Path, agent: Agent, trials: int = 200, dollars: float = 1e9, each: float = 0.1
) -> Runner:
    log = Log(folder / "results.jsonl")
    return Runner(log, TASKS, lambda c: f"config{c}", agent, Budget(trials, dollars, each))


# --- Caps ----------------------------------------------------------------------------------


def test_trials_in_flight_count_against_the_dollar_cap(tmp_path: Path) -> None:
    agent = Agent(cost=0.3)
    runner = make(tmp_path, agent, dollars=1.0, each=0.3)
    done = asyncio.run(runner.batch("search", [(0, 0), (0, 1), (0, 2), (0, 3)]))
    assert len(done) == len(agent.ran) == 3
    assert runner.stopped == "dollar budget used up"
    assert runner.budget.spent == pytest.approx(0.9)


def test_the_trial_cap_holds_whatever_is_asked(tmp_path: Path) -> None:
    agent = Agent()
    runner = make(tmp_path, agent, trials=5)
    for _ in range(4):
        asyncio.run(runner.batch("search", [(0, 0), (0, 1)]))
    assert len(agent.ran) == 5
    assert runner.stopped == "trial budget used up"


def test_a_dearer_trial_raises_what_is_set_aside_for_the_next(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent(cost=0.5), dollars=1.2, each=0.1)
    asyncio.run(runner.batch("search", [(0, 0)]))
    done = asyncio.run(runner.batch("search", [(0, 1), (0, 2)]))
    assert len(done) == 1  # 0.5 spent, 0.5 set aside, and another 0.5 does not fit in 1.2


def test_no_order_of_starts_and_ends_breaks_a_cap() -> None:
    """Visits every state a small budget can reach. Costs are in cents, so sums are exact.

    The dollar cap can only be passed by what a trial costs beyond the amount set aside for it.
    """
    trials, dollars = 7, 12
    # Trials started, cents spent, cents set aside per trial in flight, estimate, cents beyond it.
    State = tuple[int, int, tuple[int, ...], int, int]
    start: State = (0, 0, (), 2, 0)
    seen, todo = {start}, [start]
    while todo:
        used, spent, flying, estimate, beyond = todo.pop()
        assert used <= trials
        assert spent + sum(flying) <= dollars + beyond
        following: list[State] = []
        budget = Budget(trials, dollars, estimate, used, spent, len(flying))
        fits = spent + (len(flying) + 1) * estimate <= dollars
        assert (budget.take() is None) == (used < trials and fits)
        if used < trials and fits:
            following.append((budget.trials, spent, (*flying, estimate), estimate, beyond))
        for ending, aside in enumerate(flying):
            others = flying[:ending] + flying[ending + 1 :]
            for cost in (None, 0, 1, 2, 3, 5):
                budget = Budget(trials, dollars, estimate, used, spent, len(flying))
                charged = int(budget.settle(cost))
                assert charged == (estimate if cost is None else cost)
                assert budget.in_flight == len(others)
                over = beyond + max(0, charged - aside)
                after = int(budget.spent), others, int(budget.dollars_per_trial), over
                following.append((used, *after))
        for state in following:
            if state not in seen:
                seen.add(state)
                todo.append(state)
    assert len(seen) > 1000


def test_an_unknown_cost_is_charged_at_the_estimate(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent(cost=None), each=0.2)
    [trial] = asyncio.run(runner.batch("search", [(0, 0)]))
    assert trial.cost == runner.budget.spent == 0.2


# --- Cache and crashes -------------------------------------------------------------------------


def test_a_killed_run_resumes_without_paying_twice(tmp_path: Path) -> None:
    whole = Agent()
    verdict, history = asyncio.run(search(make(tmp_path / "whole", whole), SETTINGS))
    assert verdict.explanation == one(2)

    first = Agent(die_after=13)
    runner = make(tmp_path / "cut", first)
    with pytest.raises(PowerCut):
        asyncio.run(search(runner, SETTINGS))
    runner.log.close()

    second = Agent()
    runner = make(tmp_path / "cut", second)
    lost = runner.log.lost()
    runner.charge_past()
    again, resumed = asyncio.run(search(runner, SETTINGS))
    assert (again, resumed) == (verdict, history)
    finished_first = {launch.key for launch in first.ran} - {launch.key for launch in lost}
    assert finished_first
    assert not finished_first & {launch.key for launch in second.ran}
    assert runner.budget.trials == len(history) + len(lost)
    ids = [launch.id for launch in runner.log.launches.values()]
    assert len(ids) == len(set(ids))


def test_every_trial_in_the_log_counts_against_the_caps(tmp_path: Path) -> None:
    """Also those this run never asks for, for example because a config was edited since."""
    runner = make(tmp_path, Agent())
    asyncio.run(runner.batch("search", [(0, 0), (0, 1), (1, 0)]))
    runner.log.close()
    agent = Agent()
    runner = make(tmp_path, agent, trials=5)
    runner.fingerprint = lambda c: f"edited{c}"
    runner.charge_past()
    assert runner.budget.trials == 3
    assert runner.budget.spent == pytest.approx(0.3)
    asyncio.run(runner.batch("search", [(0, 0), (0, 1), (1, 0)]))
    assert len(agent.ran) == 2
    assert runner.stopped == "trial budget used up"
    assert len(runner.log.launches) == runner.budget.trials == 5


def test_only_trials_not_started_again_are_cleaned_up(tmp_path: Path) -> None:
    for _ in range(3):
        runner = make(tmp_path, Agent(die_after=0))
        with pytest.raises(PowerCut):
            asyncio.run(runner.batch("search", [(0, 0)]))
        runner.log.close()
    log = Log(tmp_path / "results.jsonl")
    assert len(log.launches) == 3
    assert [launch.id for launch in log.lost()] == ["run-search-c0-task0-r0-again2"]


def test_a_damaged_line_is_named(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent())
    asyncio.run(runner.batch("search", [(0, 0), (0, 1)]))
    runner.log.close()
    path = tmp_path / "results.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join([lines[0][:20] + b"\n", *lines[1:]]))
    for read in (Log, read_log):
        with pytest.raises(ConfigError, match="line 1 of"):
            read(path)
    path.write_bytes(b"".join(lines[1:]))  # what the message says to do
    assert len(read_log(path)) == 1


def test_a_line_cut_short_is_dropped(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent())
    asyncio.run(runner.batch("search", [(0, 0), (0, 1)]))
    runner.log.close()
    path = tmp_path / "results.jsonl"
    whole = path.read_bytes()
    path.write_bytes(whole + b'{"event": "end", "id": "run-sea')
    log = Log(path)
    assert len(log.outcomes) == 2
    log.close()
    assert path.read_bytes() == whole


@pytest.mark.parametrize("changed", ["config", "task", "phase", "repeat"])
def test_a_cached_result_is_only_used_for_the_same_trial(tmp_path: Path, changed: str) -> None:
    runner = make(tmp_path, Agent())
    asyncio.run(runner.batch("search", [(1, 1)]))
    runner.log.close()
    agent = Agent()
    runner = make(tmp_path, agent)
    if changed == "config":
        runner.fingerprint = lambda c: f"edited{c}"
    if changed == "task":
        runner.tasks = (TASKS[0], Task("task1", Path("task1"), "edited"), *TASKS[2:])
    cells = [(1, 1), (1, 1)] if changed == "repeat" else [(1, 1)]
    asyncio.run(runner.batch("confirm" if changed == "phase" else "search", cells))
    assert len(agent.ran) == 1
    assert len(runner.log.launches) == 2, "a trial took the name of an older one"


def test_two_runs_cannot_share_one_budget(tmp_path: Path) -> None:
    first = make(tmp_path, Agent())
    with pytest.raises(ConfigError, match="in use"):
        make(tmp_path, Agent())
    first.log.close()


def test_the_log_can_be_read_while_a_run_writes_it(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent())
    asyncio.run(runner.batch("search", [(0, 0), (4, 1)]))
    entries = read_log(tmp_path / "results.jsonl")
    assert [(launch.config, end and end.passed) for launch, end in entries] == [
        (0, True),
        (4, False),
    ]


def test_an_edited_task_gets_a_new_identity(tmp_path: Path) -> None:
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "task.toml").write_text("a = 1\n")
    [before] = find_tasks(tmp_path)
    (tmp_path / "t" / "check.py").write_text("assert True\n")
    [after] = find_tasks(tmp_path)
    assert before.content != after.content
    with pytest.raises(ConfigError, match="no tasks"):
        find_tasks(tmp_path / "t")


# --- Starting up ---------------------------------------------------------------------------------


def test_names_the_change_that_stops_the_agent_from_starting(tmp_path: Path) -> None:
    agent = Agent()
    agent.wont_start = 0b0010
    verdict, history = asyncio.run(search(make(tmp_path, agent), SETTINGS))
    assert verdict.explanation == one(1)
    assert verdict.reason == CRASHES
    assert len(history) < 40


def test_gives_up_early_when_nothing_runs(tmp_path: Path) -> None:
    async def dead(launch: Launch) -> Ended:
        return Ended(None, 0.0, ("DockerError",))

    runner = make(tmp_path, Agent())
    runner.execute = dead
    verdict, history = asyncio.run(search(runner, SETTINGS))
    assert verdict.outcome is Outcome.CANT_TELL
    assert "every trial crashed" in verdict.reason
    assert len(history) == 8


# --- Confirming ---------------------------------------------------------------------------------


def test_confirmation_uses_only_fresh_trials(tmp_path: Path) -> None:
    agent = Agent()
    runner = make(tmp_path, agent)
    asyncio.run(search(runner, SETTINGS))
    searched = len(agent.ran)
    found = asyncio.run(confirm(runner, one(2), SETTINGS, repeats=3))
    fresh = agent.ran[searched:]
    assert len(fresh) == 4 * 4 * 3
    assert {launch.phase for launch in fresh} == {"confirm"}
    assert found.adding.healthy == found.removing.healthy == (12, 12)
    assert found.adding.harmed == found.removing.harmed == (0, 12)
    assert found.summary == "confirmed"
    assert found.adding.drop[1] > 0.6


def test_a_check_cut_short_by_the_budget_says_so(tmp_path: Path) -> None:
    runner = make(tmp_path, Agent(), trials=22)
    found = asyncio.run(confirm(runner, one(2), SETTINGS, repeats=3))
    assert found.summary == "confirmed. The trial budget was used up after 22 of 48 trials"


@pytest.mark.parametrize(
    ("culprit", "expected"),
    [
        (one(1), (0, 0b0010, 0b1111, 0b1101)),
        (together(0, 3), (0, 0b1001, 0b1111, 0b0110)),
        (either(0, 3), (0, 0b1001, 0b1111, 0b0110)),
    ],
)
def test_confirmation_arms(culprit: Explanation, expected: tuple[int, ...]) -> None:
    assert confirmation_arms(culprit, 4) == expected


def test_a_second_hidden_culprit_shows_as_partly_confirmed() -> None:
    """Named change 0, but change 1 breaks the agent as well: removing 0 repairs nothing."""
    broken = {0b0001: False, 0b1111: False, 0b1110: False, 0: True}
    trials = [Trial(c, 0, passed) for c, passed in broken.items()] * 20
    found = compare_arms(trials, one(0), 4)
    assert found.adding.holds
    assert not found.removing.holds
    assert found.summary.startswith("partly confirmed: it breaks the good config")


def test_no_drop_is_not_confirmed() -> None:
    """20 of 30 against 18 of 30 is lower, but luck does that all the time."""
    trials = [
        Trial(c, 0, i < n) for c, n in ((0, 20), (1, 18), (15, 18), (14, 20)) for i in range(30)
    ]
    assert compare_arms(trials, one(0), 4).summary.startswith("not confirmed")


# --- Reading Harbor's results -------------------------------------------------------------------


def harbor_result(
    reward: float | None, valid: bool, started: bool = True, exceptions: tuple[str, ...] = ()
) -> SimpleNamespace:
    return SimpleNamespace(
        recorded_exceptions=lambda: [
            SimpleNamespace(exception_type=e, policy=policy_for(e)) for e in exceptions
        ],
        agent_execution=SimpleNamespace(started_at="now" if started else None),
        reward_valid=valid,
        verifier_result=None if reward is None else SimpleNamespace(rewards={"reward": reward}),
        compute_token_cost_totals=lambda: (None, None, None, 0.02),
    )


@pytest.mark.parametrize(
    ("result", "passed"),
    [
        (harbor_result(1.0, True), True),
        (harbor_result(0.0, True), False),
        (harbor_result(0.5, True), False),
        (harbor_result(None, False), None),
        (harbor_result(0.0, False, exceptions=("ApiRateLimitError",)), None),
        (harbor_result(0.0, True, exceptions=("NonZeroAgentExitCodeError",)), False),
        (harbor_result(0.0, True, exceptions=("AgentTimeoutError",)), False),
        (harbor_result(0.0, True, exceptions=("SomethingNobodyHeardOf",)), None),
        (harbor_result(0.0, True, started=False, exceptions=("NonZeroAgentExitCodeError",)), None),
    ],
)
def test_what_counts_as_a_failure(result: SimpleNamespace, passed: bool | None) -> None:
    assert read_result(result, 1.0).passed is passed


def test_only_the_type_of_an_exception_is_stored() -> None:
    ended = read_result(harbor_result(0.0, False, exceptions=("ApiError",)), 1.0)
    assert json.dumps(ended.__dict__).count("ApiError") == 1
