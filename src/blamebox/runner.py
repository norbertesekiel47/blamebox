"""Runs batches of trials: from the log if they already ran, for real if the budget allows.

One append-only file, `results.jsonl`, is the cache, the spending record and the crash record. A
line is written before a trial starts and another when it ends. After a crash the search simply
starts again: the engine asks for the same trials, and those with a finished line are not rerun.
A trial with a start and no end was lost. Its money may be gone, so it still counts as spent.
"""

import asyncio
import fcntl
import hashlib
import json
import os
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from blamebox.config import ConfigError, folder_hash
from blamebox.engine import Trial


@dataclass(frozen=True)
class Task:
    name: str
    path: Path
    content: str
    """Hash of every file in the task, so an edited task never reuses old results."""


def find_tasks(folder: Path) -> tuple[Task, ...]:
    found = [
        Task(path.name, path.resolve(), folder_hash(path))
        for path in sorted(folder.iterdir())
        if (path / "task.toml").is_file()
    ]
    if not found:
        raise ConfigError(f"no tasks in {folder}: a task is a folder with a task.toml")
    return tuple(found)


@dataclass(frozen=True)
class Launch:
    """One trial about to start. Doubles as its first line in the log."""

    id: str
    key: str
    phase: str
    batch: int
    config: int
    task: str
    repeat: int

    @property
    def cell(self) -> str:
        """What is being run, without the parts of the id that differ between runs."""
        return f"{self.phase}-c{self.config}-{self.task}-r{self.repeat}"


@dataclass(frozen=True)
class Outcome:
    """How a trial ended. `passed` is None if the agent never got a fair chance."""

    passed: bool | None
    cost: float | None
    exceptions: tuple[str, ...] = ()
    """Type names only. Messages can hold secrets, and Harbor keeps them in the trial folder."""
    seconds: float = 0.0


def save_text(path: Path, text: str) -> None:
    """Written next to the old file and swapped in, so nobody ever sees half a file."""
    half = path.with_suffix(".tmp")
    half.write_text(text)
    half.replace(path)


def save_json(path: Path, content: dict[str, Any]) -> None:
    save_text(path, json.dumps(content, indent=1) + "\n")


def read_json(path: Path) -> dict[str, Any]:
    try:
        content = json.loads(path.read_text())
    except ValueError:
        content = None
    if not isinstance(content, dict):
        raise ConfigError(f"{path} is damaged. Delete it and run the same command again")
    return content


def run_tag(folder: Path) -> str:
    """Goes into trial names, which must be unique among all containers on the machine."""
    return "bb" + hashlib.sha256(str(folder.resolve()).encode()).hexdigest()[:6]


def _parse(content: bytes, path: Path) -> tuple[dict[str, Launch], dict[str, Outcome]]:
    launches: dict[str, Launch] = {}
    outcomes: dict[str, Outcome] = {}
    for number, line in enumerate(content.splitlines(), 1):
        try:
            entry = json.loads(line)
            if entry.pop("event") == "start":
                launches[entry["id"]] = Launch(**entry)
            elif (trial := entry.pop("id")) in launches:
                entry["exceptions"] = tuple(entry["exceptions"])
                outcomes[trial] = Outcome(**entry)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ConfigError(
                f"line {number} of {path} is damaged. Delete that line to carry on. "
                "Its trial will run again if it is needed"
            ) from None
    return launches, outcomes


class Log:
    """The append-only results file. Holds a lock, so two runs cannot spend from one budget."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("a+b")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError(f"{path} is in use by another run") from None
        self._file.seek(0)
        content = self._file.read()
        whole = content[: content.rfind(b"\n") + 1]
        if whole != content:
            self._file.truncate(len(whole))  # a line cut short by a crash
        self.launches, self.outcomes = _parse(whole, path)

    def _write(self, entry: dict[str, Any]) -> None:
        self._file.write(json.dumps(entry).encode() + b"\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def start(self, launch: Launch) -> None:
        self._write({"event": "start", **asdict(launch)})
        self.launches[launch.id] = launch

    def end(self, trial: str, outcome: Outcome) -> None:
        self._write({"event": "end", "id": trial, **asdict(outcome)})
        self.outcomes[trial] = outcome

    def finished(self) -> dict[str, str]:
        """Trial id by key, for every trial that ended."""
        return {self.launches[t].key: t for t in self.outcomes}

    def lost(self) -> list[Launch]:
        """Trials that a crash cut off and that have not been started again since."""
        latest = {launch.key: t for t, launch in self.launches.items()}
        cut_off = [t for t in latest.values() if t not in self.outcomes]
        return [self.launches[t] for t in cut_off]

    def close(self) -> None:
        self._file.close()


def read_log(path: Path) -> list[tuple[Launch, Outcome | None]]:
    """The log without taking the lock, for reports. A line still being written is skipped."""
    content = path.read_bytes()
    launches, outcomes = _parse(content[: content.rfind(b"\n") + 1], path)
    return [(launch, outcomes.get(t)) for t, launch in launches.items()]


@dataclass
class Budget:
    """Hard caps. A trial is only started if it fits next to everything spent and in flight."""

    max_trials: int
    max_dollars: float
    dollars_per_trial: float
    """What to set aside for a trial until its real cost is known."""
    trials: int = 0
    spent: float = 0.0
    in_flight: int = 0

    def take(self) -> str | None:
        """Set one trial aside, or say which cap is in the way."""
        if self.trials >= self.max_trials:
            return "trial budget used up"
        if self.spent + (self.in_flight + 1) * self.dollars_per_trial > self.max_dollars + 1e-9:
            return "dollar budget used up"
        self.trials += 1
        self.in_flight += 1
        return None

    def settle(self, cost: float | None) -> float:
        """Replace what was set aside by the real cost. An unknown cost stays at the estimate."""
        self.in_flight -= 1
        charged = self.dollars_per_trial if cost is None else cost
        self.spent += charged
        self.dollars_per_trial = max(self.dollars_per_trial, charged)
        return charged


Execute = Callable[[Launch], Awaitable[Outcome]]


@dataclass
class Runner:
    log: Log
    tasks: tuple[Task, ...]
    fingerprint: Callable[[int], str]
    """Identity of a mixed config, so a cached result is never used for a different one."""
    execute: Execute
    budget: Budget
    tag: str = "run"
    stopped: str | None = None
    on_trial: Callable[[Launch, Outcome], None] = lambda launch, outcome: None
    _repeats: Counter[tuple[str, int, int]] = field(default_factory=Counter)
    _batches: int = 0
    _paid: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self._estimate = self.budget.dollars_per_trial

    def charge_past(self) -> None:
        """Count every trial in the log, also those cut off and those not asked for again.

        Call it once, before the first batch. After it, a trial from the log is free.
        """
        for trial in self.log.launches:
            outcome = self.log.outcomes.get(trial)
            self.budget.trials += 1
            self.budget.in_flight += 1
            self.budget.settle(outcome.cost if outcome else None)
            self._paid.add(trial)

    def _key(self, phase: str, config: int, task: int, repeat: int) -> str:
        identity = [self.fingerprint(config), self.tasks[task].content, phase, repeat]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    async def batch(self, phase: str, cells: Sequence[tuple[int, int]]) -> list[Trial]:
        """Run (config, task) cells side by side. Returns fewer than asked if the budget ends."""
        self._batches += 1
        known = self.log.finished()
        jobs = []
        for config, task in cells:
            repeat = self._repeats[phase, config, task]
            key = self._key(phase, config, task, repeat)
            stored = known.get(key)
            self.stopped = None if stored in self._paid else self.budget.take()
            if self.stopped:
                break
            self._repeats[phase, config, task] += 1
            jobs.append(self._one(stored, key, phase, config, task, repeat))
        return list(await asyncio.gather(*jobs))

    async def _one(
        self, known: str | None, key: str, phase: str, config: int, task: int, repeat: int
    ) -> Trial:
        if known:
            outcome = self.log.outcomes[known]
        else:
            name = f"{self.tag}-{phase}-c{config}-{self.tasks[task].name}-r{repeat}"
            trial, attempt = name, 0
            while trial in self.log.launches:  # cut off by a crash, or a config that was edited
                attempt += 1
                trial = f"{name}-again{attempt}"
            launch = Launch(trial, key, phase, self._batches, config, self.tasks[task].name, repeat)
            self.log.start(launch)
            outcome = await self.execute(launch)
            self.log.end(trial, outcome)
            self.on_trial(launch, outcome)
        if known not in self._paid:
            self.budget.settle(outcome.cost)
        # Not what the budget charged, which depends on the trials before it. A run that carries
        # on has to see the same costs again to make the same choices.
        cost = self._estimate if outcome.cost is None else outcome.cost
        return Trial(config, task, outcome.passed, cost)
