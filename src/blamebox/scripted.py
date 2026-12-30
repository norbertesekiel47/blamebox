"""An agent with no model behind it, for benchmarks that need a known culprit and no API key.

It looks at what it was really given: the model name, its version, the prompt text, the skill
folders inside the container, the MCP servers and the settings. Its `weakness` says which of those
facts break it. A trial it gets right runs the task's reference solution in the container, and a
trial it gets wrong changes nothing, so the task's own checks do the grading.

`predict` works out the same result from the config alone. If a container ever disagrees with it,
part of the config got lost on its way to the agent.
"""

import hashlib
import inspect
import shlex
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities

from blamebox.config import Mix


def is_broken(weakness: dict[str, Any], facts: str) -> bool:
    """`{"together": [...]}` needs every phrase among the facts, `{"either": [...]}` any."""
    needed = [phrase in facts for phrase in weakness.get("together", [])]
    enough = [phrase in facts for phrase in weakness.get("either", [])]
    return (bool(needed) and all(needed)) or any(enough)


def list_facts(
    model: str | None,
    version: str,
    prompt: str,
    settings: dict[str, Any],
    servers: Iterable[str],
    skills: str,
) -> str:
    lines = [f"model={model}", f"version={version}", prompt, skills]
    lines += [f"setting {k}={v}" for k, v in sorted(settings.items())]
    lines += [f"mcp server {name}" for name in servers]
    return "\n".join(lines)


def solves(rate: float, seed: int, cell: str) -> bool:
    """A die that always lands the same way for the same seed, phase, config, task and repeat."""
    roll = hashlib.sha256(f"{seed}|{cell}".encode()).digest()
    return int.from_bytes(roll[:8]) / 2**64 < rate


class ScriptedAgent(BaseAgent):  # type: ignore[misc]
    capabilities = AgentCapabilities(skills=True, mcp_servers=True)

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        tasks_dir: str = "",
        weakness: dict[str, Any] | None = None,
        pass_rate: float = 0.95,
        broken_pass_rate: float = 0.2,
        seed: int = 0,
        dollars: float = 0.02,
        version: str = "1",
        prompt_template_path: str | None = None,
        **kwargs: Any,
    ) -> None:
        base = {k: kwargs.pop(k) for k in FROM_HARBOR if k in kwargs}
        super().__init__(logs_dir=logs_dir, model_name=model_name, **base)
        self._settings, self._version = kwargs, version
        self._prompt = Path(prompt_template_path).read_text() if prompt_template_path else ""
        self._weakness = weakness or {}
        self._rates = {False: pass_rate, True: broken_pass_rate}
        self._tasks_dir, self._seed, self._dollars = Path(tasks_dir), seed, dollars

    @staticmethod
    def name() -> str:
        return "scripted"

    def version(self) -> str:
        return self._version

    async def setup(self, environment: Any) -> None:
        skills = ""
        if self.skills_dir:
            found = await environment.exec(
                command=f"cat {shlex.quote(str(self.skills_dir))}/*/SKILL.md"
            )
            skills = found.stdout or ""
        servers = [s.name for s in self.mcp_servers or []]
        self._facts = list_facts(
            self.model_name, self._version, self._prompt, self._settings, servers, skills
        )
        if is_broken(self._weakness.get("start", {}), self._facts):
            raise RuntimeError("the scripted agent was told not to start with this config")

    async def run(self, instruction: str, environment: Any, context: Any) -> None:
        # Trial names look like  tag-phase-c5-task-r0  with  -again1  after a crash.
        trial = str(self.session_id).partition("__")[0].partition("-again")[0]
        cell = trial.partition("-")[2]
        task = cell.partition("-c")[2].partition("-")[2].rpartition("-r")[0]
        works = solves(self._rates[is_broken(self._weakness, self._facts)], self._seed, cell)
        if works:
            solution = self._tasks_dir / task / "solution" / "solve.sh"
            await environment.upload_file(source_path=solution, target_path="/tmp/solve.sh")
            await environment.exec(command="bash /tmp/solve.sh")
        context.cost_usd = self._dollars
        (self.logs_dir / "scripted.txt").write_text("solved\n" if works else "did nothing\n")


FROM_HARBOR = ("logger", "mcp_servers", "skills_dir", "extra_env")
_OPTIONS = inspect.signature(ScriptedAgent.__init__).parameters


def predict(mix: Mix, cell: str) -> bool | None:
    """What a trial of this config must return: passed, failed, or None if it cannot start."""
    given = {k: mix.settings.get(k, p.default) for k, p in _OPTIONS.items()}
    facts = list_facts(
        mix.model,
        mix.version or str(given["version"]),
        mix.prompt_template(),
        {k: v for k, v in mix.settings.items() if k not in _OPTIONS},
        [str(server["name"]) for server in mix.mcp_servers],
        "\n".join((skill.path / "SKILL.md").read_text() for skill in mix.skills),
    )
    weakness = given["weakness"] or {}
    if is_broken(weakness.get("start", {}), facts):
        return None
    rate = given["broken_pass_rate" if is_broken(weakness, facts) else "pass_rate"]
    return solves(rate, given["seed"], cell)
