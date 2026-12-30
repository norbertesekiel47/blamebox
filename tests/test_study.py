"""The real-agent study, with an agent that does exactly what its config lets it. No paid calls."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import blamebox.harbor_trials
from blamebox.config import ConfigError, Mix
from blamebox.runner import Launch, Outcome, Task
from blamebox.study import main, read_study, spent

PLAN = "bench/study/study.toml"
RULES = {
    "money and dates": {"invoice-total", "receipt", "due-dates", "export-orders", "export-refunds"}
    | {"audit-log", "payment-import", "customer-list"},
    "exports": {"export-orders", "export-refunds", "export-stock", "customer-list"},
    "handbook": {"invoice-total", "due-dates", "export-stock", "order-lookup", "order-ids"}
    | {"job-runner", "payment-import", "customer-list"},
    "logging": {"export-refunds", "order-ids", "audit-log", "job-runner", "payment-import"},
}


def broken_rules(mix: Mix) -> set[str]:
    skills = {skill.path.name: skill.path.parent.name for skill in mix.skills}
    books = [server["args"] for server in mix.mcp_servers if server["name"] == "handbook"]
    found = {
        "money and dates": "1.234,56 EUR" not in mix.prompt,
        "exports": skills.get("exports") != "good",
        "handbook": books != [["2026"]],
        "logging": "padded with spaces" not in mix.prompt and "logging" not in skills,
    }
    return {rule for rule, is_broken in found.items() if is_broken}


@pytest.fixture
def launched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    ids: list[str] = []

    def executor(mix_for: Callable[[int], Mix], tasks: tuple[Task, ...], folder: Path) -> Any:
        async def execute(launch: Launch) -> Outcome:
            ids.append(launch.id)
            mix = mix_for(launch.config)
            stuck = mix.settings["max_turns"] < 5 or "ask for approval" in mix.prompt
            missing = any(launch.task in RULES[rule] for rule in broken_rules(mix))
            return Outcome(not stuck and not missing, 0.01)

        return execute

    monkeypatch.setattr(blamebox.harbor_trials, "executor", executor)
    return ids


def run(part: str, out: Path, *more: str, dollars: str = "100") -> dict[str, Any]:
    save = out.parent / f"{part}.json"
    main([PLAN, part, "--out", str(out), "--max-dollars", dollars, "--save", str(save), *more])
    result: dict[str, Any] = json.loads(save.read_text())
    return result


def test_every_plant_breaks_what_it_should_and_nothing_else(
    launched: list[str], tmp_path: Path
) -> None:
    result = run("truth", tmp_path / "study")
    assert len(result["cases"]) == 8
    assert all(result["cases"].values())
    passed = {row["config"]: row["passed"] for row in result["configs"]}
    assert passed.pop("good") == 60
    assert sorted(passed.values()) == [0, 0, 20, 20, 35, 40, 60, 60, 60]


def test_a_plant_that_does_nothing_is_not_counted(
    launched: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(RULES, "exports", set())
    monkeypatch.setitem(RULES, "logging", set())
    real = run("truth", tmp_path / "study")["cases"]
    assert {name for name, is_real in real.items() if not is_real} == {
        "old-exports-skill",
        "log-format-lost",
    }


def test_blamebox_finds_every_plant(launched: list[str], tmp_path: Path) -> None:
    rows = run("search", tmp_path / "study")["searches"]
    assert len(rows) == 24
    assert {row["grade"] for row in rows} == {"right"}
    named = [row for row in rows if row["case"] != "nothing-regressed"]
    assert {row["confirmation"] for row in named} == {"confirmed"}
    assert len(launched) == len(set(launched))


def test_a_second_call_pays_nothing_and_says_the_same(launched: list[str], tmp_path: Path) -> None:
    only = ("--only", "asks-first")
    for part in ("truth", "search"):
        before = run(part, tmp_path / "study", *only)
        paid = len(launched)
        assert run(part, tmp_path / "study", *only) == before
        assert len(launched) == paid


def test_the_dollar_limit_covers_both_parts(launched: list[str], tmp_path: Path) -> None:
    out = tmp_path / "study"
    run("truth", out, "--repeats", "1")
    after_truth = spent(out, 0.005)
    assert after_truth == pytest.approx(0.01 * len(launched))
    with pytest.raises(ConfigError, match="does not fit"):
        run("search", out, dollars=str(after_truth + 1.99))
    with pytest.raises(ConfigError, match="dollar budget used up"):
        run("truth", out, dollars=str(after_truth + 0.5))
    assert spent(out, 0.005) <= after_truth + 0.5


def test_the_dollar_limit_has_no_default(launched: list[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main([PLAN, "truth", "--out", str(tmp_path)])
    assert not launched


def test_every_culprit_hides_among_changes_that_do_not_matter() -> None:
    for case in read_study(Path(PLAN))[1]:
        assert len(case.study.changes) - len(case.truth.changes) >= 4
