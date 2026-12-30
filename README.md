# Blamebox

**Your coding agent got worse after you changed several things at once. Which change did it?**

Give Blamebox the config that worked and the one that doesn't. It splits the difference into single changes: the model, a prompt section, a skill, an MCP server, the agent version, a setting. It runs mixed configs on real container tasks and names the change, or the pair of changes, that broke the agent. If the results can't tell, it says so.

In 5,000 simulated cases with a known answer, Blamebox was right in **90%** and wrong in **0.8%**, with 190 trials on average. In the rest it said that it can't tell. The best of seven simpler methods (add one in, our scoring) was right in 78% and wrong in 3.1%, with 511 trials.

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

These numbers are from commit `f80bc32`. The search has changed since, mostly to recognise sooner that nothing regressed. A new run on fresh seeds is under way and will replace them.

25 kinds of case with 200 worlds each. In 18, one or two changes are to blame. In 7, nothing regressed. Many break the assumptions of Blamebox's own maths: uneven damage, drift, random crashes, one change hiding another.

The three groups of columns are budgets: at most 120, 240 and 480 trials with 8 changes. "Wrong" means a wrong culprit, an accusation when nothing regressed, or "no regression" when something had. The rest is "can't tell".

| Method | Right | Wrong | Trials | Right | Wrong | Trials | Right | Wrong | Trials |
| --- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| **Blamebox** | 45% | 0.6% | 108 | 75% | 0.7% | 153 | 90% | 0.8% | 190 |
| Leave one out, Fisher test | 35% | 19.4% | 128 | 49% | 14.4% | 255 | 63% | 10.5% | 511 |
| Add one in, Fisher test | 38% | 20.5% | 128 | 52% | 12.1% | 255 | 68% | 6.2% | 511 |
| Delta debugging | 25% | 3.0% | 126 | 37% | 14.6% | 232 | 63% | 26.0% | 364 |
| Delta debugging, then look for a second cause | 25% | 1.9% | 126 | 56% | 13.0% | 196 | 74% | 11.2% | 383 |
| Leave one out, our scoring | 48% | 10.8% | 128 | 67% | 9.8% | 255 | 77% | 2.6% | 511 |
| Add one in, our scoring | 48% | 17.5% | 128 | 67% | 9.6% | 255 | 78% | 3.1% | 511 |
| Random mixes, our scoring | 49% | 10.1% | 128 | 69% | 10.6% | 255 | 79% | 7.6% | 511 |

The simpler methods run with the settings that did best for them on other seeds. "Our scoring" means a fixed set of trials, weighed with Blamebox's maths. It shows how much comes from the scoring and how much from choosing the trials.

Split by what happened, against whichever simpler method did best there. Each cell is right / wrong:

| What happened | Budget | Blamebox | Best simpler method | Ahead |
| --- | --- | --: | --: | --: |
| One change | smallest | 65% / 0.1% | 68% / 3.3% | Blamebox |
| One change | middle | 87% / 0.3% | 87% / 3.3% | Blamebox |
| One change | largest | 96% / 0.4% | 95% / 2.3% | Blamebox |
| Two changes, only together | smallest | 49% / 0.5% | 35% / 21.9% | Blamebox |
| Two changes, only together | middle | 85% / 0.6% | 70% / 20.7% | Blamebox |
| Two changes, only together | largest | 96% / 0.6% | 92% / 3.8% | Blamebox |
| Two changes, either one | smallest | 45% / 2.1% | 0% / 0.0% | Blamebox |
| Two changes, either one | middle | 90% / 2.3% | 70% / 24.3% | Blamebox |
| Two changes, either one | largest | 97% / 2.3% | 95% / 4.0% | Blamebox |
| Nothing regressed | smallest | 18% / 0.1% | 88% / 0.0% | Delta debugging, then look for a second cause |
| Nothing regressed | middle | 42% / 0.2% | 95% / 0.4% | Delta debugging, then look for a second cause |
| Nothing regressed | largest | 75% / 0.3% | 98% / 0.6% | Delta debugging, then look for a second cause |

I set two goals before the run, and checked them for every kind of regression at every budget:

- **At most 5% false accusations when nothing regressed:** met in 21 of 21 checks. The worst was 1 of 200, in "none, lumpy tasks".
- **At least 90% of named culprits right:** met in 52 of 54 checks. Missed: "either, drops add up" at the smallest budget, 32 of 38; "either, one hides a weaker one" at the smallest budget, 76 of 85.

These worlds are simulated. They show how the search behaves, not how often real agents break this way.

### Real containers, scripted agent

The same comparison runs through Docker, with six planted cases in [`bench/container.toml`](bench/container.toml). Results follow here when the full run is done.

### A real agent

Not run yet. The plan is in [`bench/study/study.toml`](bench/study/study.toml): eight planted regressions on Claude Code, each measured in a larger run of its own before it counts.

## Where a simpler method wins

**When nothing regressed, Blamebox is slow to say so.** At the three budgets it settles on "no regression" in 18%, 42% and 75% of those cases. Delta debugging does in 88%, 94% and 98%, because it can stop right after comparing good with bad.

**On blatant regressions, delta debugging is as good.** When the pass rate falls from 95% to 20% and one change did it, halving the list of changes finds it in about as many trials. It has trouble with pairs that only break things together.

**If you must have an answer,** methods that always guess are right more often at the smallest budget. They are also wrong far more often.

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

The plan files are committed before the runs they describe. Neither benchmark needs an API key.

```sh
uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json
uv run python -m blamebox.containerbench bench/container.toml --out runs/container
```

The first takes about 4 minutes on 8 cores. The second needs Docker and takes about an hour. The simulated results above are saved in [`bench/results/simulated.json`](bench/results/simulated.json), and come from the first command at commit `f80bc32`.

## Development

```sh
uv run pytest                               # the tests
uv run pytest -m docker                     # a few real trials in Docker
uv run python tests/check_planted_bugs.py   # plants bugs and checks that the tests notice
uv run ruff check && uv run mypy
```

[LAB_NOTES.md](LAB_NOTES.md) lists what went wrong on the way and why.

Apache-2.0. See [LICENSE](LICENSE).
