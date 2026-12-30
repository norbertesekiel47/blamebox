"""The commands a person types, from two YAML files to the report. Only Docker is replaced."""

import asyncio
import html
import json
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

import blamebox.harbor_trials
from blamebox.cli import main
from blamebox.config import Mix
from blamebox.containerbench import pretend
from blamebox.runner import Launch, Outcome, Task, read_json, save_json
from blamebox.search import chance as shown_chance

GOOD, BAD = "bench/container/good.yaml", "bench/container/bad.yaml"
SECRET = "sk-do-not-print-me"
OUTPUT = "verifier/test-stdout.txt"
CHECK_COUNT = r'<th scope=row>.*?class=name>([^<]*)<.*?data-of="Check"[^>]*>([^<]*)<'


class Fake:
    """`harbor_trials.executor`, with the scripted agent's answers and no container."""

    def __init__(self) -> None:
        self.launched: list[str] = []
        self.crash: Callable[[Launch], bool] = lambda launch: False
        self.check: Callable[[int], bool] | None = None
        """Whether a config passes in the check, if that should not follow from the config."""
        self.hides_cost = False

    def __call__(self, mix_for: Callable[[int], Mix], tasks: tuple[Task, ...], folder: Path) -> Any:
        answer = pretend(mix_for)

        async def execute(launch: Launch) -> Outcome:
            self.launched.append(launch.id)
            await asyncio.sleep(0)  # so that the trials of a batch run side by side
            crashes = self.crash(launch)
            saved = folder / "trials" / launch.id / ("exception.txt" if crashes else OUTPUT)
            saved.parent.mkdir(parents=True)
            saved.write_text("what happened")
            if crashes:
                return Outcome(None, 0.0, ("<DockerError>",))
            outcome = await answer(launch)
            if self.check and launch.phase == "confirm":
                return replace(outcome, passed=self.check(launch.config))
            return replace(outcome, cost=None) if self.hides_cost else outcome

        return execute


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    executor = Fake()
    monkeypatch.setattr(blamebox.harbor_trials, "executor", executor)
    return executor


def command(out: Path, *more: str, good: str = GOOD, bad: str = BAD) -> list[str]:
    caps = ("--dollars-per-trial", "0.02", "--max-trials", "300", "--confirm-repeats", "2")
    return ["run", good, bad, "--tasks", "bench/tasks", "--out", str(out), *caps, *more]


def source(run: Path) -> str:
    return (run / "report.html").read_text()


def replayed(run: Path) -> dict[str, Any]:
    """The numbers behind the slider."""
    data = re.search(r'<script type="application/json">(.*?)</script>', source(run))
    assert data
    numbers: dict[str, Any] = json.loads(data[1])
    return numbers


class Page(HTMLParser):
    """Just enough of a browser: the text, the links, and whether every element is closed."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.links, self.words, self.scripts = list[str](), list[str](), 0
        self.feed(source)
        self.text = re.sub(r"\s+", " ", " ".join(self.words))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.links += [value for name, value in attrs if name == "href" and value]
        self.scripts += tag == "script"

    def handle_data(self, data: str) -> None:
        self.words.append(data)


def test_plan_lists_every_change_and_runs_nothing(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["plan", GOOD, BAD, "--tasks", "bench/tasks"]) == 0
    printed = capsys.readouterr().out
    for label in ("model", "version", "Finishing", "check-your-work", "effort", "docs-search"):
        assert label in printed
    assert "Nothing has been run" in printed
    assert "checking the culprit          176            $8.80" in printed  # what $10 leaves
    assert not fake.launched


def test_run_refuses_a_budget_that_cannot_work(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command(tmp_path / "run", "--max-dollars", "1")) == 2
    assert main(command(tmp_path / "run", "--max-trials", "100")) == 2
    assert "too few" in capsys.readouterr().err
    assert not fake.launched
    assert not (tmp_path / "run").exists()


def test_from_two_files_to_a_confirmed_culprit(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "run"
    assert main(command(out)) == 0
    first, printed = list(fake.launched), capsys.readouterr().out
    assert 'It was the model and the prompt section "Finishing", together' in printed
    assert "Confirmed." in printed
    sizes = dict(re.findall(r"^  (.*?): (.*?), between -?\d+ and \d+$", printed, re.MULTILINE))
    assert re.fullmatch(r"\d+ points lower", sizes["good, against good plus the culprit"])
    assert sizes["good, against bad minus the culprit"] == "no clear drop"
    verdict = json.loads((out / "verdict.json").read_text())
    assert (verdict["kind"], verdict["changes"]) == ("together", [0, 2])
    assert verdict["trials"] == len(first) == len(set(first))
    assert verdict["dollars"] == pytest.approx(0.02 * len(first))

    page = Page((out / "report.html").read_text())
    assert 'It was the model and the prompt section "Finishing" , together' in page.text
    assert {link for link in page.links if link.startswith("trials/")} == {
        f"trials/{trial}/{OUTPUT}" for trial in first
    }
    # The counts in "Confirmed" can be found again in the table of every trial.
    shown = dict(re.findall(CHECK_COUNT, (out / "report.html").read_text()))
    checked = verdict["confirmation"]
    assert {name: shown[name] for name in shown if shown[name]} == {
        "Good config": "{} of {}".format(*checked["adding"]["healthy"]),
        "Good plus both": "{} of {}".format(*checked["adding"]["harmed"]),
        "Bad without both": "{} of {}".format(*checked["removing"]["healthy"]),
        "Bad config": "{} of {}".format(*checked["removing"]["harmed"]),
    }

    # The same command again costs nothing and says the same.
    before = (out / "report.html").read_text()
    capsys.readouterr()
    assert main(command(out)) == 0
    again = capsys.readouterr().out
    assert f"This run is finished, after {len(first)} trials" in again
    assert "Carrying on" not in again
    assert printed.partition("\nIt was")[2] == again.partition("\nIt was")[2] != ""
    assert fake.launched == first
    assert json.loads((out / "verdict.json").read_text()) == verdict
    assert (out / "report.html").read_text() == before


def test_a_run_folder_only_takes_the_run_it_was_made_for(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "run"
    assert main(command(out)) == 0
    launched = len(fake.launched)
    assert main(command(out, "--seed", "5")) == 2
    assert "a different value for --seed. Give this one a new --out" in capsys.readouterr().err
    assert len(fake.launched) == launched


def test_an_edited_task_is_not_mixed_into_an_old_run(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks = tmp_path / "tasks"
    shutil.copytree("bench/tasks", tasks)
    line = [*command(tmp_path / "run"), "--tasks", str(tasks)]
    assert main(line) == 0
    launched = len(fake.launched)
    (tasks / "slugs" / "instruction.md").write_text("Something else.")
    assert main(line) == 2
    assert "a different value for tasks" in capsys.readouterr().err
    assert len(fake.launched) == launched


def test_carrying_on_says_what_a_crash_cost(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "run"
    assert main(command(out)) == 0
    log = out / "results.jsonl"
    lines = log.read_text().splitlines(keepends=True)
    ends = [i for i, line in enumerate(lines) if "passed" in json.loads(line)]
    log.write_text("".join(line for i, line in enumerate(lines) if i not in ends[-3:]))
    capsys.readouterr()
    assert main(command(out)) == 0
    assert "Cut off, and counted as spent: 3." in capsys.readouterr().out
    assert main(command(out)) == 0
    assert "Cut off" not in capsys.readouterr().out


def test_a_budget_that_was_too_small_can_be_raised(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    whole, raised = tmp_path / "whole", tmp_path / "raised"
    assert main(command(whole)) == 0
    straight = len(fake.launched)
    assert main(command(raised, "--max-trials", "130")) == 0
    printed = capsys.readouterr().out
    assert "Can't tell: trial budget used up" in printed
    # 96 of the 130 are kept for the check.
    for said in (printed, Page((raised / "report.html").read_text()).text):
        assert "The search could use 34 of the 130 trials" in said
        assert "such as --max-trials 260" in said
    assert main(command(raised)) == 0
    assert "Carrying on after 34 trials" in capsys.readouterr().out
    verdicts = [json.loads((out / "verdict.json").read_text()) for out in (whole, raised)]
    assert verdicts[0]["changes"] == verdicts[1]["changes"] == [0, 2]
    # Every trial paid for before the limit was raised is used.
    assert len(fake.launched) - straight == straight == verdicts[1]["trials"]


@pytest.mark.parametrize("flag", ["--max-trials", "--confirm-repeats", "--parallel"])
@pytest.mark.parametrize("value", ["0", "-3", "2.5", "many"])
def test_a_count_has_to_make_sense(fake: Fake, tmp_path: Path, flag: str, value: str) -> None:
    with pytest.raises(SystemExit):
        main(command(tmp_path, f"{flag}={value}"))
    assert not fake.launched


@pytest.mark.parametrize("flag", ["--max-dollars", "--dollars-per-trial"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "much"])
def test_an_amount_has_to_make_sense(fake: Fake, tmp_path: Path, flag: str, value: str) -> None:
    with pytest.raises(SystemExit):
        main(command(tmp_path, f"{flag}={value}"))
    assert not fake.launched


def test_costs_that_the_agent_does_not_report_are_shown_as_an_estimate(
    fake: Fake, tmp_path: Path
) -> None:
    assert main(command(tmp_path / "known")) == 0
    assert "estimate" not in Page((tmp_path / "known" / "report.html").read_text()).text
    fake.hides_cost = True
    assert main(command(tmp_path / "unknown")) == 0
    assert "an estimate" in Page((tmp_path / "unknown" / "report.html").read_text()).text


def test_a_setup_that_never_runs_has_no_lead(fake: Fake, tmp_path: Path) -> None:
    fake.crash = lambda launch: True
    assert main(command(tmp_path)) == 0
    text = Page((tmp_path / "report.html").read_text()).text
    assert "Every trial crashed" in text
    assert "best lead" not in text
    assert "chance it is involved" not in text


def test_the_example_fits_the_default_limits() -> None:
    assert main(["plan", GOOD, BAD, "--tasks", "bench/tasks"]) == 0
    assert main(["plan", GOOD, BAD, "--tasks", "bench/tasks", "--max-dollars", "1"]) == 2


def test_crashes_are_reported_and_blamed(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.crash = lambda launch: bool(launch.config >> 5 & 1)
    assert main(command(tmp_path)) == 0
    printed = capsys.readouterr().out
    assert 'It was the MCP server "docs-search", and with it the agent crashes' in printed
    # The last line before the verdict is about the question that the verdict answers.
    progress = re.findall(r"^ *\d+ trials .*$", printed, re.MULTILINE)
    assert progress[-1].endswith('what makes it crash: MCP server "docs-search"')
    assert "nothing has run yet" in progress[0]
    source = (tmp_path / "report.html").read_text()
    assert "<DockerError>" not in source  # an exception name is data, never markup
    assert "&lt;DockerError&gt;" in source
    text = Page(source).text
    assert "the agent crashes instead of finishing" in text
    assert "    crash  good plus" in printed  # a config by the numbers of the plan
    # The page answers one question. Every trial with the change crashed, and none without it.
    log = [json.loads(line) for line in (tmp_path / "results.jsonl").read_text().splitlines()]
    crashed = sum(line["event"] == "start" and line["config"] >> 5 & 1 for line in log)
    healthy = len(log) // 2 - crashed
    assert f"{crashed} of {crashed} trials crashed with <DockerError>" in text
    assert f"With it 0 of {crashed} finished" in text
    assert f"Without it {healthy} of {healthy} finished" in text
    sure = json.loads((tmp_path / "verdict.json").read_text())["probability"]
    assert sure < 0.99
    assert f'{100 * sure:.0f}% MCP server "docs-search"' in text


def test_no_secret_reaches_the_terminal_or_the_files(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_API_KEY", SECRET)
    for name in ("good", "bad"):
        text = Path(f"bench/container/{name}.yaml").read_text()
        text = text.replace(f"{name}/", f"{Path('bench/container', name).resolve()}/")
        text += 'env: {API_KEY: "${MY_API_KEY}", REGION: "' + name + '-private-region"}\n'
        (tmp_path / f"{name}.yaml").write_text(text)
    configs = {name: str(tmp_path / f"{name}.yaml") for name in ("good", "bad")}
    assert main(command(tmp_path / "run", **configs)) == 0
    written = capsys.readouterr().out + "".join(
        path.read_text() for path in (tmp_path / "run").rglob("*") if path.is_file()
    )
    assert 'environment variable "REGION"' in written
    assert SECRET not in written
    assert "private-region" not in written


def test_a_label_cannot_break_the_page(fake: Fake, tmp_path: Path) -> None:
    evil = "</script><script>alert(1)</script>"
    for name in ("good", "bad"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "prompt.md").write_text(f"# {evil}\n\nas few commands as possible {name}\n")
        (tmp_path / f"{name}.yaml").write_text(
            f"import_path: blamebox.scripted:ScriptedAgent\nprompt: {name}/prompt.md\n"
            f"model: same\nsettings: {{effort: {name}, tasks_dir: bench/tasks, "
            f'weakness: {{either: ["possible bad"]}}}}\n'
        )
    configs = {name: str(tmp_path / f"{name}.yaml") for name in ("good", "bad")}
    assert main(command(tmp_path / "run", **configs)) == 0
    source = (tmp_path / "run" / "report.html").read_text()
    assert Page(source).scripts == 2  # the numbers of the chart and the page's own code
    assert evil not in source
    assert "&lt;/script" in source


def test_report_can_be_written_while_a_run_is_going(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command(tmp_path)) == 0
    (tmp_path / "verdict.json").unlink()
    lines = (tmp_path / "results.jsonl").read_text().splitlines(keepends=True)
    (tmp_path / "results.jsonl").write_text("".join(lines[:21]))
    assert main(["report", str(tmp_path)]) == 0
    text = Page((tmp_path / "report.html").read_text()).text
    assert "Not finished yet" in text
    assert "renews itself" not in text
    done = sum("passed" in json.loads(line) for line in lines[:21])
    assert f"{done} trials finished so far, and {21 - 2 * done} still running or cut off" in text
    assert "carry on with this: uv run blamebox run bench/container/good.yaml" in text
    assert "No change stands out" in text
    assert "Nothing stands out yet" in text

    # Later in the search the changes are ranked, and the sentence repeats their numbers.
    (tmp_path / "results.jsonl").write_text("".join(lines[:60]))
    assert main(["report", str(tmp_path)]) == 0
    text = Page((tmp_path / "report.html").read_text()).text
    ranked = re.findall(r'<li class="(\w*)"><i class=switch>.*?<b>([^<]*)</b>', source(tmp_path))
    chances = [float(html.unescape(chance).strip("<>%")) for _, chance in ranked]
    assert chances == sorted(chances, reverse=True)
    assert ranked[0][0] == "suspect"
    assert f"({html.unescape(ranked[0][1])})" in text


@pytest.mark.parametrize(
    ("bad", "says"),
    [
        ("agent: [claude", "not valid YAML near line"),
        ("agent: {a: 1}", "agent should be text"),
        ("agent: x\nsettings: [1, 2]", "settings should be a mapping"),
        ("agent: x\nenv: KEY", "env should be a mapping"),
        ("agent: x\nskills: review", "skills should be a list"),
        ("agent: x\nskills: [{a: 1}]", "list of folders"),
        ("agent: x\nmcp_servers: [docs]", "needs a name"),
        (
            "agent: x\nmcp_servers: [{name: docs, headers: [a]}]",
            "headers of docs has the wrong form",
        ),
        ("agent: x\nprompt: missing.md", "missing.md"),
        ("agent: x\n1: 2", "unknown field 1"),
        ("agent: x\nversion: 2.10", "put the version in quotes"),
        ("agent: x\nversion: 010", "put the version in quotes"),
        ("agent: x\nmodel: 5", "put the model in quotes"),
        ("", "should be a YAML mapping"),
    ],
)
def test_a_bad_config_gets_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad: str, says: str
) -> None:
    (tmp_path / "bad.yaml").write_text(bad)
    assert main(["plan", GOOD, str(tmp_path / "bad.yaml"), "--tasks", "bench/tasks"]) == 2
    said = capsys.readouterr().err
    assert says in said
    assert str(tmp_path) in said


@pytest.mark.parametrize(
    ("line", "says"),
    [
        ("agent: claude-cod", "Agent name claude-cod is not valid"),
        ("agent: claude-code\nsettings: {max_turn: 3}", "Unknown option 'max_turn'"),
        ('agent: claude-code\nenv: {KEY: "${NOBODY_SET_THIS}"}', "'NOBODY_SET_THIS' not found"),
        ("agent: claude-code\nmcp_servers: [{name: d, transport: http}]", "'url' is required"),
        ("import_path: no_such_module:Agent", "No module named 'no_such_module'"),
    ],
)
def test_a_config_harbor_cannot_use_is_refused_before_anything_runs(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str, says: str
) -> None:
    (tmp_path / "bad.yaml").write_text(line)
    bad = str(tmp_path / "bad.yaml")
    assert main(command(tmp_path / "run", bad=bad)) == 2
    said = capsys.readouterr().err
    assert "the bad config will not start. Harbor refuses this config" in said
    assert says in said
    assert main(["plan", GOOD, bad, "--tasks", "bench/tasks"]) == 2
    printed = capsys.readouterr().out
    assert "A run would be refused" in printed
    assert says in printed
    assert not fake.launched


def test_a_limit_can_be_raised_but_not_lowered(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command(tmp_path)) == 0
    launched = len(fake.launched)
    assert main(command(tmp_path, "--max-trials", "200")) == 2
    assert "holds a run with --max-trials 300. A limit can be raised" in capsys.readouterr().err
    assert len(fake.launched) == launched


def test_a_run_file_without_its_run_is_named(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command(tmp_path)) == 0
    (tmp_path / "run.json").write_text("{}")
    assert main(["report", str(tmp_path)]) == 2
    assert "run.json is damaged" in capsys.readouterr().err


def test_a_task_or_two_come_with_a_warning(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["plan", GOOD, BAD, "--tasks", "bench/tasks"]) == 0
    assert "With only" not in capsys.readouterr().out
    shutil.copytree("bench/tasks/slugs", tmp_path / "slugs")
    assert main(["plan", GOOD, BAD, "--tasks", str(tmp_path)]) == 0
    assert "With only 1 task, expect" in capsys.readouterr().out


def test_the_saved_command_is_the_one_that_was_typed(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for program, says in (("bin/blamebox", "blamebox"), ("x/__main__.py", "python -m blamebox")):
        out = tmp_path / says
        monkeypatch.setattr("sys.argv", [program, *command(out)])
        assert main() == 0
        assert read_json(out / "run.json")["command"].startswith(f"uv run {says} run bench/")


@pytest.mark.parametrize("name", ["run.json", "verdict.json"])
def test_a_damaged_file_is_named(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    assert main(command(tmp_path)) == 0
    (tmp_path / name).write_text('{"half')
    for line in (["report", str(tmp_path)], command(tmp_path)):
        assert main(line) == 2
        assert f"{tmp_path / name} is damaged" in capsys.readouterr().err
    (tmp_path / name).unlink()
    assert main(command(tmp_path)) == 0


def test_a_kill_while_saving_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "run.json"
    save_json(path, {"whole": 1})

    def killed(self: Path, text: str) -> int:
        with self.open("w") as file:
            file.write(text[:5])
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "write_text", killed)
    with pytest.raises(KeyboardInterrupt):
        save_json(path, {"whole": 2})
    assert read_json(path) == {"whole": 1}


def test_tied_changes_are_one_change(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The planted pair is the model and one prompt section: changes 1 and 3 of the plan."""
    assert main(command(tmp_path, "--tie", "3,1")) == 0
    printed = capsys.readouterr().out
    assert "5 changes between good and bad" in printed
    assert 'It was the model tied to prompt section "Finishing"' in printed
    text = Page((tmp_path / "report.html").read_text()).text
    assert "It was the model tied to" in text
    assert "model and Finishing" in text
    detail = json.loads((tmp_path / "run.json").read_text())["changes"][0]["detail"]
    assert detail.startswith("model scripted/small-1 → scripted/small-2; prompt section reworded")
    assert main(command(tmp_path)) == 2
    assert "a different value for changes" in capsys.readouterr().err


@pytest.mark.parametrize("numbers", ["1", "1,1", "1,9"])
def test_a_tie_needs_two_changes_from_the_list(
    capsys: pytest.CaptureFixture[str], numbers: str
) -> None:
    assert main(["plan", GOOD, BAD, "--tasks", "bench/tasks", "--tie", numbers]) == 2
    assert "cannot tie" in capsys.readouterr().err


def test_a_passed_dollar_limit_is_explained(fake: Fake, tmp_path: Path) -> None:
    assert main(command(tmp_path)) == 0
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    explained = "because trials that were already running cost more than expected"
    assert explained not in Page((tmp_path / "report.html").read_text()).text
    (tmp_path / "verdict.json").write_text(json.dumps({**verdict, "dollars": 10.5}))
    assert main(["report", str(tmp_path)]) == 0
    assert explained in Page((tmp_path / "report.html").read_text()).text


def test_changes_that_need_each_other_are_mentioned_and_not_blamed(
    fake: Fake, tmp_path: Path
) -> None:
    assert main(command(tmp_path)) == 0
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    clear = {"outcome": "no regression", "kind": "split", "confirmation": None}
    (tmp_path / "verdict.json").write_text(json.dumps({**verdict, **clear}))
    assert main(["report", str(tmp_path)]) == 0
    source = (tmp_path / "report.html").read_text()
    text = Page(source).text
    assert "Nothing got worse" in text
    assert "belong together: with only one of them, the agent can break" in text
    assert "guilty" not in source.partition("<body")[2]


def test_the_version_and_the_module_answer(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert re.match(r"blamebox \d", capsys.readouterr().out)
    done = subprocess.run(
        [sys.executable, "-m", "blamebox", "--version"], capture_output=True, text=True, check=False
    )
    assert done.stdout.startswith("blamebox ")


def test_a_bad_task_folder_gets_a_message(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan", GOOD, BAD, "--tasks", GOOD]) == 2
    assert GOOD in capsys.readouterr().err


def test_the_replay_ends_at_the_verdict(fake: Fake, tmp_path: Path) -> None:
    assert main(command(tmp_path)) == 0
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    data = replayed(tmp_path)
    assert data["trials"][0] == 0
    assert data["trials"][-1] == sum("-search-" in trial for trial in fake.launched)
    assert data["bands"][0][-1] == pytest.approx(verdict["probability"], abs=1e-3)
    for step in range(len(data["trials"])):  # nothing is left out of the chart
        assert sum(band[step] for band in data["bands"]) == pytest.approx(1, abs=1e-3)
    # Both culprits come first, and each is at least as likely as the two of them together.
    assert min(change[-1] for change in data["changes"][:2]) >= data["bands"][0][-1] - 1e-3
    assert max(change[-1] for change in data["changes"][2:]) < 0.05


def test_when_nothing_got_worse_the_page_has_one_number_for_it(fake: Fake, tmp_path: Path) -> None:
    for name in ("good", "bad"):
        text = Path(f"bench/container/{name}.yaml").read_text()
        text = text.replace(f"{name}/", f"{Path('bench/container', name).resolve()}/")
        (tmp_path / f"{name}.yaml").write_text(text[: text.index("  weakness:")])
    configs = {name: str(tmp_path / f"{name}.yaml") for name in ("good", "bad")}
    run = tmp_path / "run"
    assert main(command(run, **configs)) == 0
    verdict = json.loads((run / "verdict.json").read_text())
    assert verdict["outcome"] == "no regression"
    assert replayed(run)["bands"][0][-1] == pytest.approx(verdict["probability"], abs=1e-3)
    text = Page(source(run)).text
    assert "Chance it is involved" not in text
    assert "enough to blame it" not in text


@pytest.mark.parametrize(
    ("chance", "shown"),
    [(1.0, ">99%"), (0.9949, ">99%"), (0.99, "99%"), (0.5, "50%"), (0.01, "1%"), (0.0, "<1%")],
)
def test_no_chance_is_shown_as_certain(chance: float, shown: str) -> None:
    assert shown_chance(chance) == shown


def test_a_trial_without_saved_files_is_not_a_link(fake: Fake, tmp_path: Path) -> None:
    assert main(command(tmp_path)) == 0
    shutil.rmtree(tmp_path / "trials")
    assert main(["report", str(tmp_path)]) == 0
    assert not [link for link in Page(source(tmp_path)).links if link.startswith("trials/")]
    assert "opens what" not in Page(source(tmp_path)).text


@pytest.mark.parametrize(
    ("line", "says"),
    [
        (["plan", "nope.yaml", BAD, "--tasks", "bench/tasks"], "there is no nope.yaml"),
        (["plan", GOOD, BAD, "--tasks", "README.md"], "README.md is a file, and this needs a fol"),
        (["report", "bench"], "bench is not the folder of a run"),
    ],
)
def test_a_wrong_path_is_explained(
    capsys: pytest.CaptureFixture[str], line: list[str], says: str
) -> None:
    assert main(line) == 2
    said = capsys.readouterr().err
    assert says in said
    assert "Errno" not in said


@pytest.mark.parametrize(
    ("passes", "opens", "found"),
    [
        (lambda config: True, "It may have been", "but 48 new trials showed no clear drop"),
        (lambda config: config != 0b101, "It was probably", "it breaks the good config, but"),
        (lambda config: config == 0, "Part of it was", "Something else is broken too"),
        (lambda config: config & 0b101 != 0b101, "It was", "48 new trials confirm it"),
    ],
)
def test_the_headline_says_what_the_check_found(
    fake: Fake,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    passes: Callable[[int], bool],
    opens: str,
    found: str,
) -> None:
    """The search names the planted pair, changes 1 and 3. Then the fresh trials decide."""
    fake.check = passes
    assert main(command(tmp_path, "--confirm-repeats", "1")) == 0
    printed, page = capsys.readouterr().out, source(tmp_path)
    assert f'\n{opens} the model and the prompt section "Finishing", together\n' in printed
    title, _, support = page.partition("<h1>")[2].partition("</h1>")
    assert title.startswith(f"{opens} the <b>model</b> and the")
    assert found in Page(support.partition("</div>")[0]).text
    assert ('<main class="doubt">' in page) is (opens == "It may have been")
    assert ("confirm it" in support.partition("</div>")[0]) is (opens == "It was")


@pytest.mark.parametrize("count", [1, 2])
def test_a_run_with_one_or_two_changes_ends_with_a_report(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str], count: int
) -> None:
    for name in ("good", "bad"):
        (tmp_path / f"{name}.yaml").write_text(
            f"import_path: blamebox.scripted:ScriptedAgent\nmodel: scripted/{name}\n"
            + (f'version: "{name}-1"\n' if count == 2 else "")
            + 'settings: {tasks_dir: bench/tasks, weakness: {either: ["model=scripted/bad"]}}\n'
        )
    configs = {name: str(tmp_path / f"{name}.yaml") for name in ("good", "bad")}
    assert main(command(tmp_path / "run", **configs)) == 0
    printed, page = capsys.readouterr().out, source(tmp_path / "run")
    assert f"{count} change{'s' * (count - 1)} between good and bad" in printed
    assert "It was the model\nConfirmed." in printed
    assert "It was the model" in Page(page).text
    data = replayed(tmp_path / "run")
    assert sum(band[-1] for band in data["bands"]) == pytest.approx(1, abs=1e-3)
    assert page.count("<div class=duel>") == count  # one change: both comparisons are the same


def test_the_report_can_be_watched_while_the_run_is_going(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("blamebox.cli.LIVE_EVERY", 0)
    seen: list[str] = []

    def look(launch: Launch) -> bool:
        seen.append(source(tmp_path))
        return False

    fake.crash = look
    assert main(command(tmp_path)) == 0
    assert all('<main class="live">' in page and "Still running" in page for page in seen)
    assert "No trial has finished yet" in seen[0]
    assert "docs-search" in seen[0]  # the changes are known before the first trial
    assert "new trials are checking its answer" in seen[-1]
    # A trial that is running has not crashed, and nobody knows its cost yet.
    assert any("class='mark running'" in page for page in seen)
    assert not any("Cut off" in page or "id=crashed" in page for page in seen)
    assert not any("reported no cost" in page for page in seen)
    counts = [int(n) for page in seen for n in re.findall(r"(\d+) trials finished so far", page)]
    assert counts == sorted(counts)
    assert len(set(counts)) > 15
    assert "live" not in source(tmp_path).partition("<main")[2].partition(">")[0]


def test_a_stopped_run_leaves_a_page_that_says_so(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def stop(launch: Launch) -> bool:
        if len(fake.launched) >= 30:
            signal.raise_signal(signal.SIGINT)  # what Ctrl-C does
        return False

    fake.crash = stop
    # A shell makes the programs it runs in the background deaf to this signal.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        assert main(command(tmp_path)) == 130
    finally:
        signal.signal(signal.SIGINT, before)
    assert "Not finished yet" in source(tmp_path)
    assert '<main class="live">' not in source(tmp_path)


def test_without_an_answer_the_chart_starts_with_the_top_of_the_list(
    fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command(tmp_path, "--max-trials", "132")) == 0
    printed = capsys.readouterr().out
    text, data = Page(source(tmp_path)).text, replayed(tmp_path)
    assert "Can't tell which change it was" in text
    assert data["bands"][0] == data["changes"][0]  # one number for the first, in both places
    for step in range(len(data["trials"])):
        assert sum(band[step] for band in data["bands"]) == pytest.approx(1, abs=1e-3)
    said = re.findall(r"The likeliest to be involved: [^.]*", printed)
    assert said
    assert said[-1] in text  # the terminal and the page give the same leads
    assert "enough to blame it" not in text
