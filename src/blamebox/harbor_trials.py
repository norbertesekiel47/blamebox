"""The only file that talks to Harbor and Docker."""

import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from blamebox.config import Mix
from blamebox.runner import Launch, Outcome, Task

os.environ["HARBOR_TELEMETRY"] = "0"


def agent_config(mix: Mix, folder: Path) -> Any:
    """A mix as Harbor's AgentConfig. The prompt goes in a file that Harbor fills in per task."""
    from harbor.models.trial.config import AgentConfig

    kwargs = dict(mix.settings)
    if mix.version is not None:
        kwargs["version"] = mix.version
    if mix.prompt.strip():
        folder.mkdir(parents=True, exist_ok=True)
        template = folder / f"prompt-{mix.fingerprint()[:16]}.md"
        template.write_text(mix.prompt_template())
        kwargs["prompt_template_path"] = str(template)
    return AgentConfig(
        name=mix.agent,
        import_path=mix.import_path,
        model_name=mix.model,
        skills=[skill.path for skill in mix.skills],
        mcp_servers=list(mix.mcp_servers),
        kwargs=kwargs,
        env=mix.env,
    )


def read_result(result: Any, seconds: float) -> Outcome:
    """Pass, fail, or neither if the trial says nothing about how well the agent works.

    Harbor grades a trial whatever happened to it, and calls the grade valid for exception types it
    does not know, such as a failed copy into the container. It also advises to retry those, so it
    does not trust them either. Here a grade only counts if the agent got to run and either
    finished or failed in a way that is its own doing: a bad exit code, a timeout, a refusal.
    """
    exceptions = result.recorded_exceptions()
    ran = result.agent_execution is not None and result.agent_execution.started_at is not None
    passed = None
    if ran and result.reward_valid and not any(e.policy.should_retry for e in exceptions):
        rewards = result.verifier_result.rewards
        passed = float(rewards.get("reward", min(rewards.values()))) >= 1.0
    return Outcome(
        passed=passed,
        cost=result.compute_token_cost_totals()[3],
        exceptions=tuple(e.exception_type for e in exceptions),
        seconds=round(seconds, 1),
    )


def executor(
    mix_for: Callable[[int], Mix], tasks: tuple[Task, ...], folder: Path
) -> Callable[[Launch], Any]:
    """Runs one launch as one Harbor trial, with its files under `folder`/trials."""
    from harbor.models.trial.config import TaskConfig, TrialConfig
    from harbor.trial.trial import Trial

    paths = {task.name: task.path for task in tasks}

    async def execute(launch: Launch) -> Outcome:
        began = time.monotonic()
        try:
            config = TrialConfig(
                task=TaskConfig(path=paths[launch.task]),
                agent=agent_config(mix_for(launch.config), folder / "prompts"),
                trials_dir=folder / "trials",
                trial_name=launch.id,
            )
            result = await (await Trial.create(config)).run()
        except Exception as error:  # Harbor records most failures. This is for the ones it raises.
            return Outcome(None, None, (type(error).__name__,), round(time.monotonic() - began, 1))
        return read_result(result, time.monotonic() - began)

    return execute


def remove_leftovers(lost: list[Launch]) -> int:
    """Remove what trials that a crash cut off left in Docker. Touches nothing else.

    Compose labels everything it creates with a project name, which Harbor derives from the trial
    name. Only exact matches for our own lost trials are removed.
    """
    removed = 0
    for launch in lost:
        project = re.sub(r"[^a-z0-9_-]", "-", f"{launch.id}__env".lower())
        label = f"label=com.docker.compose.project={project}"
        for listing, delete in (
            (("ps", "-aq"), ("rm", "-f")),
            (("network", "ls", "-q"), ("network", "rm")),
            (("image", "ls", "-q"), ("image", "rm")),
        ):
            found = _docker(*listing, "--filter", label).split()
            if found:
                _docker(*delete, *found)
                removed += len(found)
    return removed


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    return done.stdout
