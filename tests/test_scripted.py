"""The scripted agent decides from what it was given, and `predict` from the config. They agree."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from blamebox.config import compare, load, mix
from blamebox.containerbench import read_plan
from blamebox.runner import Launch
from blamebox.scripted import ScriptedAgent, predict

GOOD, BAD = load(Path("bench/container/good.yaml")), load(Path("bench/container/bad.yaml"))
CHANGES = compare(GOOD, BAD)
PLAN = read_plan(Path("bench/container.toml"))


class Container:
    """Records what the agent does instead of doing it."""

    def __init__(self, skills: str) -> None:
        self.skills, self.uploaded = skills, list[Path]()

    async def exec(self, command: str) -> SimpleNamespace:
        return SimpleNamespace(stdout=self.skills if command.startswith("cat") else "")

    async def upload_file(self, source_path: Path, target_path: str) -> None:
        self.uploaded.append(source_path)


def run_agent(folder: Path, config: int, launch: Launch, weakness: dict[str, Any]) -> bool | None:
    built = mix(GOOD, BAD, CHANGES, config)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.md").write_text(built.prompt_template())
    agent = ScriptedAgent(
        logs_dir=folder,
        model_name=built.model,
        version=built.version or "1",
        prompt_template_path=str(folder / "prompt.md"),
        skills_dir="/skills",
        mcp_servers=[SimpleNamespace(name=s["name"]) for s in built.mcp_servers],
        **{**built.settings, "weakness": weakness},
    )
    agent.session_id = f"{launch.id}__agent"
    box = Container("".join((s.path / "SKILL.md").read_text() for s in built.skills))
    context = SimpleNamespace(cost_usd=None)
    try:
        asyncio.run(agent.setup(box))
    except RuntimeError:
        return None
    asyncio.run(agent.run("", box, context))
    assert context.cost_usd == 0.02
    assert all(path.is_file() for path in box.uploaded)
    return bool(box.uploaded)


@pytest.mark.parametrize("case", PLAN.cases, ids=lambda c: c.folder)
def test_what_the_agent_does_is_what_its_config_says(tmp_path: Path, case: Any) -> None:
    seen = set()
    for config in (0, 63, *(1 << i for i in range(6)), 0b000101):
        for phase, again in (("search", ""), ("confirm", "-again2")):
            launch = Launch(
                f"bbabc123-{phase}-c{config}-config-layers-r1{again}",
                *("key", phase, 1, config, "config-layers", 1),
            )
            did = run_agent(tmp_path / launch.id, config, launch, case.weakness)
            built = mix(GOOD, BAD, CHANGES, config)
            built.settings["weakness"] = case.weakness
            assert did is predict(built, launch.cell)
            seen.add(did)
    assert len(seen) > 1 or case.truth.kind == "none"


@pytest.mark.parametrize("case", PLAN.cases, ids=lambda c: c.folder)
def test_each_case_is_broken_by_its_culprit_and_nothing_else(case: Any) -> None:
    """Pass rates over many rolls, for every one of the 64 mixes."""
    for config in range(64):
        built = PLAN.mix(case, 0, config)
        rolls = [predict(built, f"check-c{config}-task-r{r}") for r in range(60)]
        present = [bool(config >> c & 1) for c in case.truth.changes]
        broken = any(present) if case.truth.kind == "either" else bool(present) and all(present)
        assert (sum(r is True for r in rolls) < 30) == broken, (case.name, config)
