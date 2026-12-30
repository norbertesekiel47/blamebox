# Blamebox

**Your coding agent got worse after you changed several things at once. Which change did it?**

Give Blamebox the config that worked and the one that doesn't. It splits the difference into single changes: the model, a prompt section, a skill, an MCP server, the agent version, a setting. It runs mixed configs on real container tasks and names the change, or the pair of changes, that broke the agent. If the results can't tell, it says so.

<!-- headline -->
In 7,200 simulated cases with a known answer and at most 480 trials each, Blamebox was right in **94%** and wrong in **2.0%**, with 152 trials on average. In the rest it said that it can't tell. The best of seven simpler methods (add one in, our scoring) was right in 80% and wrong in 4.4%, with 501 trials.
<!-- /headline -->

![The report of a run: the verdict, how the probabilities moved with every batch of trials, and the six changes ranked by their chance to be involved](docs/report.png)

Built on [Harbor](https://github.com/harbor-framework/harbor), which runs the agent and grades it in a container.

## Try it

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12. You don't need an API key: the agent is a script that gets worse when two of six changes come together.

```sh
uv sync
uv run blamebox plan bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks
uv run blamebox run bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks \
    --max-trials 250 --dollars-per-trial 0.02 --confirm-repeats 1 --out runs/demo
```

`plan` lists the changes and what a run may cost, and runs nothing. `run` takes a few minutes here. Open `runs/demo/report.html` while it runs and watch the probabilities move. When it has finished, you can play the search back, and every trial links to the output of its tests. The dollars in this demo are made up.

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

- **Limits are checked before every trial**, and trials still running count too. The number of trials is never passed. The dollars can be, by as much as the running trials cost above the estimate, because the price is known only afterwards.
- **You can stop it.** Run the same command again and it carries on. Finished trials are never paid for twice. Limits can be raised later, not lowered.
- **Changes that need each other can move together.** If a new skill calls a new server, `--tie 2,5` makes changes 2 and 5 of the `plan` list one change.
- **Culprits are checked.** After naming one, it runs new trials: the good config with and without the culprit, and the bad one with and without it. The drop it reports comes from those trials only. The headline says "It was" only if they confirm it. Otherwise it says "It was probably", "Part of it was" or "It may have been", and why.
- **Secrets are not printed.** Changes to environment values, headers and server arguments are named, never shown. Harbor saves the config of each trial in the output folder, so write secrets as `${NAME}`. Values that look like a secret are refused.

## Results

### Simulated regressions

<!-- kinds -->
36 kinds of case with 200 worlds each. In 26, one or two changes are to blame. In 10, nothing regressed.
<!-- /kinds -->

Many break the assumptions of Blamebox's own maths: uneven damage, damage to a single task, drift, random crashes, failures that come in batches, one change hiding another, two that only need each other.

This is the fourth run on seeds the search had never seen. After each earlier run a review found a gap, the search or its opponents changed, and new seeds were drawn. [The plan file](bench/simulated.toml) says what changed each time.

Each cell is right / wrong, then the average number of trials used. The columns are budgets for 8 changes. Cases with 12 changes get 40% more, so some averages are above the limit. "Wrong" means a wrong culprit, an accusation when nothing regressed, or "no regression" when something had. The rest is "can't tell".

<!-- simulated -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 53% / 1.4%, 102 | 83% / 1.8%, 135 | 94% / 2.0%, 152 |
| Leave one out, Fisher test | 35% / 20.3%, 125 | 47% / 14.8%, 251 | 60% / 12.7%, 501 |
| Add one in, Fisher test | 36% / 20.3%, 125 | 47% / 14.8%, 251 | 62% / 10.8%, 501 |
| Delta debugging | 25% / 4.3%, 124 | 37% / 14.4%, 229 | 62% / 26.5%, 363 |
| Delta debugging, then look for a second cause | 25% / 3.7%, 124 | 54% / 16.5%, 193 | 70% / 13.1%, 381 |
| Add one in, our scoring | 40% / 13.1%, 125 | 66% / 14.9%, 251 | 80% / 4.4%, 501 |
<!-- /simulated -->

The simpler methods run with the settings that did best for them on other seeds. At the smallest budget, that makes delta debugging spend everything on comparing good with bad, so with 8 changes it never names a culprit. "Our scoring" means a fixed set of trials, weighed with Blamebox's maths: the best of three such designs. It shows how much comes from the scoring and how much from choosing the trials. [docs/results.md](docs/results.md) has the other two.

Split by what happened, against whichever simpler method did best there. Each cell is right / wrong:

<!-- by-cause -->
| What happened | Budget | Blamebox | Best simpler method | Ahead |
| --- | --- | --: | --: | --: |
| One change | smallest | 55% / 1.7% | 52% / 12.2% | Blamebox |
| One change | middle | 83% / 1.9% | 78% / 7.7% | Blamebox |
| One change | largest | 94% / 2.2% | 92% / 2.8% | Blamebox |
| Two changes, only together | smallest | 40% / 0.5% | 32% / 26.1% | Blamebox |
| Two changes, only together | middle | 81% / 0.8% | 69% / 19.2% | Blamebox |
| Two changes, only together | largest | 96% / 1.0% | 89% / 5.4% | Blamebox |
| Two changes, either one | smallest | 37% / 2.9% | 0% / 0.2% | Blamebox |
| Two changes, either one | middle | 81% / 4.1% | 57% / 27.6% | Blamebox |
| Two changes, either one | largest | 94% / 4.4% | 90% / 6.1% | Blamebox |
| Nothing regressed | smallest | 67% / 0.1% | 90% / 0.0% | Delta debugging, then look for a second cause |
| Nothing regressed | middle | 86% / 0.4% | 95% / 0.3% | Delta debugging |
| Nothing regressed | largest | 95% / 0.4% | 98% / 0.7% | Delta debugging, then look for a second cause |
<!-- /by-cause -->

<!-- checking -->
After naming a culprit, Blamebox checks it with new trials: 96 with 12 tasks, at the defaults. They are not in the table. Of 4,909 right names, it confirmed 50% fully and 33% in part. Of 116 wrong names, it confirmed 16% fully and 55% in part. Its job is to measure the drop. It doesn't catch every wrong name.
<!-- /checking -->

I set two goals before the run, and checked them for every kind of regression at every budget:

<!-- goals -->
- **At most 5% false accusations when nothing regressed:** met in 27 of 27 checks. The worst was 4 of 200, in "none, many bad batches".
- **At least 90% of named culprits right:** met in 76 of 81 checks. Missed: "either, on different tasks" at the smallest budget, 23 of 42; "either, on different tasks" at the middle budget, 126 of 155; "either, on different tasks" at the largest budget, 167 of 200; "either, one hides a weaker one" at the smallest budget, 62 of 77; "either, one hides a weaker one" at the middle budget, 154 of 173.
<!-- /goals -->

These worlds are simulated. They show how the search behaves, not how often real agents break this way.

### Real containers, scripted agent

The same comparison through Docker. The agent is a script with a planted weakness, and every trial really passes its config to a container. Each cell is one run with at most 96 trials: the grade and the trials it took. One run per case shows that the path from YAML to container works, not how often a method is right. For that, see the share in brackets: the same run without Docker, on 200 other seeds.

<!-- containers -->
| Planted cause | Blamebox | Leave one out, Fisher test | Add one in, Fisher test | Delta debugging, then look for a second cause |
| --- | --: | --: | --: | --: |
| One, a skill | right, 32 (100%) | right, 96 (98%) | right, 96 (98%) | right, 48 (98%) |
| One, an MCP server | right, 40 (98%) | right, 96 (98%) | right, 96 (100%) | wrong, 48 (100%) |
| Both together, model and prompt | right, 32 (100%) | right, 96 (96%) | can't tell, 96 (0%) | can't tell, 96 (46%) |
| Either alone, version or setting | right, 56 (98%) | can't tell, 96 (0%) | right, 96 (99%) | half, 60 (96%) |
| Nothing regressed | right, 32 (100%) | right, 96 (99%) | right, 96 (99%) | right, 24 (99%) |
| Does not start, version | right, 24 (100%) | right, 96 (100%) | right, 96 (100%) | right, 54 (100%) |
<!-- /containers -->

### A real agent

Not run yet. The plan is in [`bench/study/study.toml`](bench/study/study.toml): eight planted regressions on Claude Code, each measured in a larger run of its own before it counts.

## Where a simpler method wins

<!-- nothing-regressed -->
**When nothing regressed, delta debugging says so sooner.** At the three budgets it settles on "no regression" in 90%, 95% and 98% of those cases, and Blamebox in 67%, 86% and 95%. It can stop right after comparing good with bad.
<!-- /nothing-regressed -->

<!-- behind -->
**Case by case, some simpler method is often ahead.** Taking the best of the seven for each kind of case, which nobody could know beforehand: 15 of 36 at the smallest budget (6 with one culprit, 9 with none, 0 with a pair); 13 of 36 at the middle budget (4 with one culprit, 9 with none, 0 with a pair); 15 of 36 at the largest budget (4 with one culprit, 8 with none, 3 with a pair). [docs/results.md](docs/results.md) has every case.
<!-- /behind -->

<!-- blatant -->
**On a blatant regression with one culprit, any method will do.** When the pass rate falls from 95% to 20%, all four methods in the table above are right at least 97.5% of the time. Blamebox only saves trials: 34 on average, against 55 for delta debugging and 96 for the fixed designs.
<!-- /blatant -->

## How it works

1. It lists what could have happened. Nothing regressed, though two changes may need each other. One change did it. Two changes did it, together or each on its own. Or it was something bigger, which it won't name.
2. Every result moves the probability of each explanation. Tasks can be easy or hard, and a regression may leave some alone.
3. The next trials are those that should teach the most about the cause per dollar.
4. It stops when one explanation is at least 97% likely, or when the budget is gone.
5. It checks the culprit with new trials.

[docs/methods.md](docs/methods.md) explains the maths in plain words, including where it fails.

## Limits

- At most 12 changes. With more, split the difference first.
- Small drops take many trials. A drop of 10 points can cost more to find than it is worth.
- It assumes that the agent stays the same during a run. A provider that changes the model behind a name breaks that.

<!-- weak-spots -->
Two kinds of regression are easy to get wrong. When two culprits hurt different tasks, Blamebox named only one of them in 9%, 14% and 16% of those cases at the three budgets. When a single task of 12 breaks, it said that nothing regressed in 12%, 14% and 14%.
<!-- /weak-spots -->

<!-- three-changes -->
Causes of three or more changes are declined, not found. In the benchmark, Blamebox named something anyway in 3.3%, 4.3% and 4.3% of such cases at the three budgets.
<!-- /three-changes -->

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
| [Simulated benchmark](bench/results/simulated.json) | `uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json` | `6f4571a` |
| [Container benchmark](bench/results/container.json) | `uv run python -m blamebox.containerbench bench/container.toml --out runs/container --save bench/results/container.json` | `6f4571a` |
| [The same without Docker, 200 seeds](bench/results/container_rehearsal.json) | `uv run python -m blamebox.containerbench bench/container.toml --rehearse 200 --save bench/results/container_rehearsal.json` | `6f4571a` |
<!-- /sources -->

On a busy laptop with 12 cores, the first took 14 minutes and the second an hour and a half with Docker. Neither needs an API key. The settings of the simpler methods come from `bench/tune.py` and `bench/tune_container.py`, on seeds the benchmarks don't use.

## Development

```sh
uv run pytest                               # the tests
uv run pytest -m docker                     # a few real trials in Docker
uv run python tests/check_planted_bugs.py   # plants bugs and checks that the tests notice
uv run ruff check && uv run mypy
```

[LAB_NOTES.md](LAB_NOTES.md) lists what went wrong on the way and why.

Apache-2.0. See [LICENSE](LICENSE).
