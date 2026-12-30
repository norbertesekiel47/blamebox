"""Run single (config, task) cells through Harbor in Docker. No API key needed.

HARBOR_TELEMETRY=0 PYTHONPATH=prototype/harbor_probe python prototype/harbor_probe/go.py
"""
import asyncio, time
from pathlib import Path
from harbor.models.trial.config import AgentConfig, TaskConfig, TrialConfig
from harbor.trial.trial import Trial

HERE = Path(__file__).parent
def cell(changes, i):
    agent = AgentConfig(import_path="planted:PlantedAgent", kwargs=dict(changes=changes, culprit=["a", "b"]))
    return TrialConfig(task=TaskConfig(path=HERE / "task"), agent=agent, trials_dir=Path("jobs/probe"), trial_name=f"{'-'.join(changes)}-{i}-{int(time.time())}")

async def main():
    gate, t = asyncio.Semaphore(4), time.time()
    async def one(c):
        async with gate:
            return await (await Trial.create(c)).run()
    rs = await asyncio.gather(*(one(cell(ch, i)) for ch in (["a"], ["b"], ["a", "b", "c"]) for i in range(2)))
    for r in rs:
        print(r.config.agent.kwargs["changes"], "valid", r.reward_valid, r.verifier_result and r.verifier_result.rewards, [e.exception_type for e in r.recorded_exceptions()])
    print(f"{len(rs)} trials in {time.time() - t:.1f}s")
asyncio.run(main())
