"""The real thing: Harbor, Docker and a killed process. Skipped where Docker is not running."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from blamebox.runner import Launch, Log, read_log
from blamebox.scripted import predict

pytestmark = pytest.mark.docker


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    return done.stdout


if not shutil.which("docker") or not docker("info", "--format", "{{.ServerVersion}}").strip():
    pytest.skip("Docker is not running", allow_module_level=True)


def ours(launches: list[Launch]) -> list[str]:
    """Containers, networks and images that belong to these trials."""
    names = [
        *docker("ps", "-a", "--format", "{{.Names}}").split(),
        *docker("network", "ls", "--format", "{{.Name}}").split(),
        *docker("image", "ls", "--format", "{{.Repository}}").split(),
    ]
    return [n for n in names if any(n.startswith(launch.id) for launch in launches)]


def test_a_killed_run_cleans_up_and_carries_on(tmp_path: Path) -> None:
    tasks = tmp_path / "tasks"
    for name in ("slugs", "paginate"):
        shutil.copytree(Path("bench/tasks") / name, tasks / name)
    out = tmp_path / "run"
    command = [
        *(sys.executable, "-m", "blamebox.cli", "run"),
        *("bench/container/good.yaml", "bench/container/bad.yaml"),
        *("--tasks", str(tasks), "--out", str(out), "--dollars-per-trial", "0.02"),
        *("--max-trials", "16", "--confirm-repeats", "1", "--parallel", "2"),
    ]
    first = subprocess.Popen(command, stdout=subprocess.DEVNULL, start_new_session=True)
    log = out / "results.jsonl"
    deadline = time.monotonic() + 240

    def halfway() -> bool:
        """Something finished, and something is running in a container right now."""
        entries = read_log(log) if log.exists() else []
        running = [launch for launch, end in entries if end is None]
        up = docker("ps", "--format", "{{.Names}}")
        return len(running) < len(entries) and any(launch.id in up for launch in running)

    while not halfway():
        assert first.poll() is None, "the run ended before it could be killed"
        assert time.monotonic() < deadline
        time.sleep(0.1)
    os.killpg(first.pid, signal.SIGKILL)
    first.wait()
    before = read_log(log)
    lost = [launch for launch, end in before if end is None]
    assert ours(lost), "nothing was left behind, so this would prove nothing"

    label = "blamebox-test=bystander"
    bystander = docker("run", "-d", "--rm", "--label", label, "python:3.12-slim", "sleep", "300")
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        assert docker("ps", "-q", "--filter", f"label={label}").strip(), "removed a stranger"
    finally:
        docker("rm", "-f", bystander.strip())
    assert done.returncode == 0, done.stderr
    assert f"Cut off, and counted as spent: {len(lost)}." in done.stdout

    after = read_log(log)
    assert after[: len(before)][0] == before[0]
    keys = [launch.key for launch, end in after if end]
    assert len(keys) == len(set(keys)), "a finished trial was paid for twice"
    assert not ours([launch for launch, _ in after])
    assert len(after) <= 16
    assert (out / "report.html").exists()
    saved = json.loads((out / "verdict.json").read_text())
    assert saved["trials"] == len(after)

    # What each container did is what its config says, so nothing was lost on the way in.
    from blamebox.config import compare, load, mix

    good, bad = load(Path("bench/container/good.yaml")), load(Path("bench/container/bad.yaml"))
    changes = compare(good, bad)
    for launch, end in after:
        if end:
            assert end.passed is predict(mix(good, bad, changes, launch.config), launch.cell)
    Log(log).close()
