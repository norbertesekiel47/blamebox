import random
from harbor.agents.base import BaseAgent
class PlantedAgent(BaseAgent):
    def __init__(self, logs_dir, model_name=None, changes=(), culprit=(), p_good=1.0, p_bad=0.0, **kw):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kw)
        self.p = p_bad if set(culprit) and set(culprit) <= set(changes) else p_good
    @staticmethod
    def name(): return "planted"
    def version(self): return "0"
    async def setup(self, environment): pass
    async def run(self, instruction, environment, context):
        ok = random.random() < self.p
        await environment.exec(command=f"echo {'ok' if ok else 'broken'} > /app/out.txt")
        context.cost_usd = 0.0
