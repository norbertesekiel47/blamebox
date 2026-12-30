# Blamebox

**Your coding agent got worse after you changed several things at once. Which change did it?**

Give Blamebox the config that worked and the one that doesn't. It splits the difference into single changes: the model, a prompt section, a skill, an MCP server, the agent version, a setting. It runs mixed configs on real container tasks and names the change, or the pair of changes, that broke the agent. If the results can't tell, it says so.

<!-- headline -->
In 6,000 simulated cases with a known answer, Blamebox was right in **95%** and wrong in **1.3%**, with 148 trials on average. In the rest it said that it can't tell. The best of seven simpler methods (add one in, our scoring) was right in 78% and wrong in 4.0%, with 506 trials.
<!-- /headline -->

![The report of a run: the verdict, how the probabilities moved, and every trial](docs/report.png)

Built on [Harbor](https://github.com/harbor-framework/harbor), which runs the agent and grades it in a container.

## Try it

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12. You don't need an API key: the agent is a script that gets worse when two of six changes come together.

```sh
uv sync
uv run blamebox plan bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks
uv run blamebox run bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks \
    --max-trials 250 --dollars-per-trial 0.02 --confirm-repeats 1 --out runs/demo
```

`plan` lists the changes and what a run may cost, and runs nothing. `run` takes a few minutes here and ends with a report in `runs/demo/report.html`. The dollars in this demo are made up.

## Use it on your agent

Write both configs as YAML. Any agent that Harbor can run will do.

```yaml
agent: claude-code
version: "2.1.358"
model: anthropic/claude-haiku-5-5
prompt: prompt.md               # split into sections at its headings
skills: [skills/exports]        # folders with a SKILL.md
mcp_servers:
  - {name: handbook, transport: stdio, command: handbook, args: ["2026"]}
settings: {max_turns: 40, reasoning_effort: medium}
env: {MY_TOKEN: "${MY_TOKEN}"}  # secrets stay in your environment
```

The tasks are a folder of Harbor tasks that the good config can mostly pass. Four is about the least that works, and more tasks beat more repeats.

- **Limits are hard.** `--max-trials` and `--max-dollars` are checked before every trial, and trials still running count too.
- **You can stop it.** Run the same command again and it carries on. Finished trials are never paid for twice.
- **Culprits are checked.** After naming one, it runs new trials: the good config with and without the culprit, and the bad one with and without it. The drop it reports comes from those trials only.
- **Secrets are not printed.** Changes to environment values, headers and server arguments are named, never shown.

## Results

### Simulated regressions

30 kinds of case with 200 worlds each. In 22, one or two changes are to blame. In 8, nothing regressed. Many break the assumptions of Blamebox's own maths: uneven damage, drift, random crashes, one change hiding another, tasks that are harder or easier than it expects.

Each cell is right / wrong, then the average number of trials used. The columns are budgets for 8 changes. Cases with 12 changes get 40% more, so some averages are above the limit. "Wrong" means a wrong culprit, an accusation when nothing regressed, or "no regression" when something had. The rest is "can't tell".

<!-- simulated -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 55% / 1.0%, 98 | 84% / 1.3%, 131 | 95% / 1.3%, 148 |
| Leave one out, Fisher test | 35% / 20.6%, 126 | 48% / 14.1%, 253 | 62% / 10.8%, 506 |
| Add one in, Fisher test | 36% / 20.0%, 126 | 51% / 11.7%, 253 | 66% / 7.0%, 506 |
| Delta debugging | 24% / 2.8%, 125 | 53% / 28.4%, 181 | 63% / 25.8%, 366 |
| Delta debugging, then look for a second cause | 24% / 1.9%, 125 | 56% / 13.6%, 198 | 77% / 10.8%, 316 |
| Leave one out, our scoring | 48% / 15.6%, 126 | 64% / 9.0%, 253 | 77% / 5.3%, 506 |
| Add one in, our scoring | 41% / 12.8%, 126 | 68% / 11.8%, 253 | 78% / 4.0%, 506 |
| Random mixes, our scoring | 47% / 11.1%, 126 | 69% / 12.7%, 253 | 76% / 8.2%, 506 |
<!-- /simulated -->

The simpler methods run with the settings that did best for them on other seeds. "Our scoring" means a fixed set of trials, weighed with Blamebox's maths. It shows how much comes from the scoring and how much from choosing the trials.

Split by what happened, against whichever simpler method did best there. Each cell is right / wrong:

<!-- by-cause -->
| What happened | Budget | Blamebox | Best simpler method | Ahead |
| --- | --- | --: | --: | --: |
| One change | smallest | 59% / 1.5% | 60% / 6.9% | Blamebox |
| One change | middle | 83% / 1.8% | 86% / 5.5% | Blamebox |
| One change | largest | 95% / 1.9% | 92% / 2.7% | Blamebox |
| Two changes, only together | smallest | 39% / 0.7% | 30% / 31.5% | Blamebox |
| Two changes, only together | middle | 81% / 1.2% | 63% / 20.4% | Blamebox |
| Two changes, only together | largest | 95% / 1.2% | 90% / 8.8% | Blamebox |
| Two changes, either one | smallest | 43% / 1.8% | 0% / 0.2% | Blamebox |
| Two changes, either one | middle | 88% / 1.8% | 69% / 22.1% | Blamebox |
| Two changes, either one | largest | 97% / 1.8% | 95% / 3.7% | Blamebox |
| Nothing regressed | smallest | 68% / 0.1% | 90% / 0.0% | Delta debugging, then look for a second cause |
| Nothing regressed | middle | 84% / 0.2% | 95% / 1.5% | Delta debugging |
| Nothing regressed | largest | 94% / 0.3% | 99% / 0.1% | Delta debugging, then look for a second cause |
<!-- /by-cause -->

<!-- checking -->
After naming a culprit, Blamebox checks it with new trials: 96 with 12 tasks, at the defaults. They are not in the table. Of 4,207 right names, it confirmed 52% fully and 34% in part. Of 62 wrong names, it confirmed 19% fully and 52% in part. Its job is to measure the drop. It doesn't catch every wrong name.
<!-- /checking -->

I set two goals before the run, and checked them for every kind of regression at every budget:

<!-- goals -->
- **At most 5% false accusations when nothing regressed:** met in 24 of 24 checks. The worst was 3 of 200, in "none, hard tasks".
- **At least 90% of named culprits right:** met in 64 of 66 checks. Missed: "either, drops add up" at the smallest budget, 32 of 36; "either, one hides a weaker one" at the smallest budget, 60 of 75.
<!-- /goals -->

These worlds are simulated. They show how the search behaves, not how often real agents break this way.

### Real containers, scripted agent

The same comparison through Docker. The agent is a script with a planted weakness, and every trial really passes its config to a container. Each cell is one run with at most 96 trials: the grade and the trials it took. One run per case shows that the path from YAML to container works, not how often a method is right. For that, see the share in brackets: the same run without Docker, on 200 other seeds.

<!-- containers -->
| Planted cause | Blamebox | Leave one out, Fisher test | Add one in, Fisher test | Delta debugging, then look for a second cause |
| --- | --: | --: | --: | --: |
| One, a skill | right, 32 (100%) | right, 96 (98%) | right, 96 (98%) | right, 48 (98%) |
| One, an MCP server | right, 36 (100%) | right, 96 (98%) | right, 96 (100%) | wrong, 48 (100%) |
| Both together, model and prompt | right, 36 (100%) | right, 96 (96%) | can't tell, 96 (0%) | can't tell, 96 (46%) |
| Either alone, version or setting | right, 64 (99%) | can't tell, 96 (0%) | right, 96 (99%) | half, 60 (96%) |
| Nothing regressed | can't tell, 96 (99%) | right, 96 (99%) | right, 96 (99%) | right, 24 (99%) |
| Does not start, version | right, 24 (100%) | right, 96 (100%) | right, 96 (100%) | right, 54 (100%) |
<!-- /containers -->

These containers ran with an earlier version of the search, which was slower to see that nothing had regressed. The shares in brackets are from the current one. A new container run is under way.

### A real agent

Not run yet. The plan is in [`bench/study/study.toml`](bench/study/study.toml): eight planted regressions on Claude Code, each measured in a larger run of its own before it counts.

## Where a simpler method wins

<!-- nothing-regressed -->
**When nothing regressed, delta debugging says so sooner.** At the three budgets it settles on "no regression" in 90%, 95% and 98% of those cases, and Blamebox in 68%, 84% and 94%. It can stop right after comparing good with bad.
<!-- /nothing-regressed -->

<!-- behind -->
**Case by case, some simpler method is often ahead.** Taking the best of the seven for each kind of case, which nobody could know beforehand: 13 of 30 at the smallest budget (5 with one culprit, 8 with none, 0 with a pair); 14 of 30 at the middle budget (7 with one culprit, 7 with none, 0 with a pair); 8 of 30 at the largest budget (1 with one culprit, 7 with none, 0 with a pair). [docs/results.md](docs/results.md) has every case.
<!-- /behind -->

<!-- blatant -->
**On a blatant regression with one culprit, any method will do.** When the pass rate falls from 95% to 20%, all four methods in the table above are right at least 97.5% of the time. Blamebox only saves trials: 33 on average, against 55 for delta debugging and 96 for the fixed designs.
<!-- /blatant -->

## How it works

1. It lists what could have happened. Nothing regressed. One change did it. Two changes did it, together or each on its own. Or it was something bigger, which it won't name.
2. Every result moves the probability of each explanation. Tasks can be easy or hard, and a regression may leave some alone.
3. The next trials are those that should teach the most about the cause per dollar.
4. It stops when one explanation is at least 97% likely, or when the budget is gone.
5. It checks the culprit with new trials.

[docs/methods.md](docs/methods.md) explains the maths in plain words, including where it fails.

## Limits

- At most 12 changes. With more, split the difference first.
- Causes of three or more changes are declined, not found.
- Small drops take many trials. A drop of 10 points can cost more to find than it is worth.
- It assumes that the agent stays the same during a run. A provider that changes the model behind a name breaks that.

## Similar projects

The idea is not new, and these came first:

- [kodingcaif/agent-bisect](https://github.com/kodingcaif/agent-bisect) splits the difference between two agent configs and runs delta debugging over recorded API traces. It also finds changes that only break things together, and re-tests its answer on fresh samples.
- [rshruti29/noisebisect](https://github.com/rshruti29/noisebisect) and [hauntsaninja/git_bayesect](https://github.com/hauntsaninja/git_bayesect) search a commit history when the test is noisy. git_bayesect also uses Bayesian inference and picks each step by expected entropy.

Blamebox differs in three ways. It runs real container tasks, so a skill, an MCP server or an agent version can be to blame. It looks for pairs where either change alone is enough, which a search for one smallest cause can miss. And it weighs what a trial should teach against what it costs.

## Reproduce the numbers

The plan files were committed before the runs they describe. A test checks that this page matches the result files.

<!-- sources -->
| Result | Command | Commit |
| --- | --- | --- |
| [Simulated benchmark](bench/results/simulated.json) | `uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json` | `843439e` |
| [Container benchmark](bench/results/container.json) | `uv run python -m blamebox.containerbench bench/container.toml --out runs/container` | `f5f47e2` |
| [The same without Docker, 200 seeds](bench/results/container_rehearsal.json) | `uv run python -m blamebox.containerbench bench/container.toml --rehearse 200` | `843439e` |
<!-- /sources -->

The first takes about 5 minutes on 8 cores, the second about an hour with Docker. Neither needs an API key. The settings of the simpler methods come from `bench/tune.py` and `bench/tune_container.py`, on seeds the benchmarks don't use.

## Development

```sh
uv run pytest                               # the tests
uv run pytest -m docker                     # a few real trials in Docker
uv run python tests/check_planted_bugs.py   # plants bugs and checks that the tests notice
uv run ruff check && uv run mypy
```

[LAB_NOTES.md](LAB_NOTES.md) lists what went wrong on the way and why.

Apache-2.0. See [LICENSE](LICENSE).
