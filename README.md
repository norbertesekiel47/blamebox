# Blamebox

**Your coding agent got worse after you changed several things at once. Which change did it?**

Give Blamebox the config that worked and the one that doesn't. It splits the difference into single changes: the model, a prompt section, a skill, an MCP server, the agent version, a setting. It runs mixed configs on real container tasks and names the change, or the pair of changes, that broke the agent. If the results can't tell, it says so.

<!-- headline -->
In 8,600 simulated cases with a known answer, Blamebox was right in **95%** and wrong in **1.8%**, with 148 trials on average. In the rest it said that it can't tell. The best of seven simpler methods (leave one out, our scoring), set to be as careful, was right in 79% and wrong in 4.2%, with 489 trials.
<!-- /headline -->

<!-- study-headline -->
On a real agent, Claude Code with Claude Haiku 5.5, it searched 21 times for a planted regression. It named exactly what was planted in 15, one of two culprits in 3, and nothing in 3, where a later run found no drop to explain. In 3 more, where nothing had regressed, it blamed nothing. [The details](#a-real-agent).
<!-- /study-headline -->

![The report of a run: the verdict, how the probabilities moved with every batch of trials, and the six changes ranked by their chance to be involved](docs/report.png)

Built on [Harbor](https://github.com/harbor-framework/harbor), which runs the agent and grades it in a container.

## Try it

You need macOS or Linux, Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12. You don't need an API key: the agent is a script that gets worse when two of six changes come together.

```sh
uv sync
uv run blamebox plan bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks
uv run blamebox run bench/container/good.yaml bench/container/bad.yaml --tasks bench/tasks \
    --max-trials 250 --dollars-per-trial 0.02 --out runs/demo
```

`plan` lists the changes and what a run may cost, and runs nothing. `run` takes 5 to 15 minutes here, depending on how busy the machine is. Open `runs/demo/report.html` while it runs and watch the probabilities move. When it has finished, you can play the search back, and every trial links to the output of its tests. The dollars in this demo are made up.

## Use it on your agent

The configs go through Harbor, which knows Claude Code and many other agents. Blamebox has been run on Claude Code, in [the study below](#a-real-agent), and on the scripted agent of the demo. Others are untested.

Write both configs as YAML:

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

| Field | What it is |
| --- | --- |
| `agent` | An agent that Harbor knows, by name. For your own, give `import_path: my_module:MyAgent` instead. |
| `version` | The agent version to install, in quotes. |
| `model` | As Harbor writes it: `provider/model`, in quotes if it looks like a number. |
| `prompt` | A text file that is put before the instruction of every task. It isn't the agent's system prompt or its `CLAUDE.md`. |
| `skills` | Folders with a `SKILL.md`. A skill counts as changed if any file in it did. |
| `mcp_servers` | `name`, `transport`, then `url` and `headers`, or `command` and `args`. The command has to be in the task's image. |
| `settings` | The agent's own options. `uv run harbor agent schema claude-code` lists them. One that the agent doesn't have is refused before anything runs, if the agent lists its options. |
| `env` | Environment variables for the agent. |

Your model key isn't in the file. Harbor takes it from your environment, for example `ANTHROPIC_API_KEY`.

The tasks are a folder of [Harbor tasks](https://github.com/harbor-framework/harbor) that the good config can mostly pass: an instruction, a `Dockerfile` and a test script each. [`bench/tasks/slugs`](bench/tasks/slugs) is a small one. Put everything that the tests need in the image, because a download during grading can time out and look like a failure. Four tasks are about the least that works, and more tasks beat more repeats.

<!-- cost -->
A run costs what its trials cost. In the simulations below, a search took 148 trials on average, and checking a right answer took 165 more. `plan` shows the most that your limits allow. In the study on a real agent, with a cheap model and small tasks, both together cost $0.22 on average.
<!-- /cost -->

- **Limits are checked before every trial**, and trials still running count too. The number of trials is never passed. The dollars can be, by as much as the running trials cost above the estimate, because the price is known only afterwards.
- **You can stop it.** Run the same command again and it carries on. Finished trials are never paid for twice. Limits can be raised later, not lowered.
- **Changes that need each other can move together.** If a new skill calls a new server, `--tie 2,5` makes changes 2 and 5 of the `plan` list one change.
- **Culprits are checked.** After naming one, it runs new trials: the good config with and without the culprit, and the bad one with and without it. It goes on until the answer is clear, for at most six rounds. The drop it reports comes from those trials only. The headline says "It was" only if they confirm it. Otherwise it says "It was probably", "Part of it was" or "It may have been", and why.
- **Secrets are not printed.** Changes to environment values, headers and server arguments are named, never shown. Harbor saves the config of each trial in the output folder, so write secrets as `${NAME}`. Values that look like a secret are refused. That is a safety net, and it can't know every kind of secret.
- **Scripts can read the answer.** `verdict.json` in the output folder has the `outcome` ("named", "no regression" or "can't tell"), the `text` of the answer, and what the check made of it as `standing`. The command exits with 0 for all three outcomes, and with 2 if it couldn't run.

## Results

### Simulated regressions

<!-- kinds -->
43 kinds of case with 200 worlds each. In 31, one or two changes are to blame. In 12, nothing regressed.
<!-- /kinds -->

Many break the assumptions of Blamebox's own maths: uneven damage, damage to a single task, drift, random crashes, failures that come in batches, one change hiding another, two that only need each other.

This is the fifth run on seeds the search had never seen. After each earlier run a review found a gap, the search or its opponents changed, and new seeds were drawn. [The plan file](bench/simulated.toml) says what changed each time.

Each cell is right / wrong, then the average number of trials used. The columns are budgets for 8 changes. Cases with 12 changes get 40% more, so some averages are above the limit, and those with 4 tasks get 20% less. "Wrong" means a wrong culprit, an accusation when nothing regressed, or "no regression" when something had. The rest is "can't tell".

**Careful against careful.** Blamebox only names a culprit at 97% certainty. Here each simpler method has the settings that were right most often on other seeds while wrong in at most 5% of the cases. If no setting managed that, it has the one with the fewest mistakes:

<!-- simulated -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 52% / 1.3%, 99 | 83% / 1.7%, 131 | 95% / 1.8%, 148 |
| Leave one out, Fisher test | 36% / 18.9%, 122 | 49% / 13.5%, 244 | 63% / 11.7%, 489 |
| Add one in, Fisher test | 36% / 23.0%, 122 | 46% / 16.3%, 244 | 62% / 12.7%, 489 |
| Delta debugging | 4% / 4.8%, 121 | 8% / 3.3%, 238 | 54% / 27.1%, 361 |
| Delta debugging, then look for a second cause | 26% / 5.2%, 119 | 9% / 1.3%, 239 | 65% / 11.3%, 374 |
| Leave one out, our scoring | 29% / 4.3%, 122 | 57% / 4.4%, 244 | 79% / 4.2%, 489 |
<!-- /simulated -->

**Guess against guess.** Here a wrong name costs as much as a right one earns, so guessing pays. The simpler methods have the settings that did best at that, and Blamebox names whatever leads when its budget runs out:

<!-- guessing -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 77% / 5.9%, 99 | 93% / 3.1%, 131 | 97% / 2.1%, 148 |
| Leave one out, Fisher test | 36% / 18.9%, 122 | 49% / 14.5%, 244 | 63% / 11.7%, 489 |
| Add one in, Fisher test | 36% / 23.0%, 122 | 46% / 16.3%, 244 | 62% / 12.7%, 489 |
| Delta debugging | 28% / 7.7%, 118 | 39% / 17.3%, 216 | 62% / 27.8%, 340 |
| Delta debugging, then look for a second cause | 28% / 5.6%, 119 | 55% / 17.3%, 182 | 70% / 13.0%, 361 |
| Leave one out, our scoring | 49% / 16.9%, 122 | 68% / 10.5%, 244 | 78% / 3.3%, 489 |
<!-- /guessing -->

<!-- settings -->
Tuned for right minus wrong, the simpler methods choose loose settings: a Fisher test at 0.05 to 0.4, or a certainty of 0.4 to 0.7. To be careful, those with our scoring need 0.5 to 0.8. A stricter Fisher test accuses less, but it calls more real regressions "nothing regressed". At the largest budget, none of the four methods that use one stayed under 5% mistakes at any setting tried. At the middle one, delta debugging only does so by hardly ever answering. Blamebox names a culprit at 0.97, and its guess is any lead above 0.5.
<!-- /settings -->

"Our scoring" means a fixed set of trials, weighed with Blamebox's maths: the best of three such designs. It shows how much comes from the scoring and how much from choosing the trials. [docs/results.md](docs/results.md) has the other two.

Split by what happened, careful Blamebox against whichever guessing method did best there, by right minus wrong. Each cell is right / wrong:

<!-- by-cause -->
| What happened | Budget | Blamebox | Best simpler method | Ahead |
| --- | --- | --: | --: | --: |
| One change | smallest | 54% / 1.6% | 46% / 10.9% | Blamebox |
| One change | middle | 83% / 2.0% | 79% / 10.0% | Blamebox |
| One change | largest | 94% / 2.3% | 90% / 3.3% | Blamebox |
| Two changes, only together | smallest | 38% / 0.6% | 36% / 29.6% | Blamebox |
| Two changes, only together | middle | 80% / 0.8% | 70% / 17.4% | Blamebox |
| Two changes, only together | largest | 96% / 0.9% | 90% / 5.3% | Blamebox |
| Two changes, either one | smallest | 31% / 3.1% | 4% / 4.7% | Blamebox |
| Two changes, either one | middle | 79% / 4.2% | 62% / 26.6% | Blamebox |
| Two changes, either one | largest | 94% / 4.3% | 89% / 5.9% | Blamebox |
| Nothing regressed | smallest | 71% / 0.0% | 92% / 0.1% | Delta debugging, then look for a second cause |
| Nothing regressed | middle | 89% / 0.0% | 96% / 0.6% | Delta debugging |
| Nothing regressed | largest | 97% / 0.1% | 99% / 0.2% | Delta debugging, then look for a second cause |
<!-- /by-cause -->

After naming a culprit, Blamebox checks it with new trials, which the tables above leave out. This is how its headline then opened, at the largest budget:

<!-- checking -->
| Headline | "It was" | "Part of it was" | "It was probably" | "It may have been" | Trials |
| --- | --: | --: | --: | --: | --: |
| 5,838 right names | 79% | 1% | 11% | 9% | 165 |
| 131 wrong names | 34% | 27% | 26% | 13% | 201 |
<!-- /checking -->

<!-- confirmed-wrong -->
The check asks whether undoing the named changes repairs the agent. That is what you need to know, but it isn't proof that the name is exact. Of the 45 wrong names under "It was", undoing them helps in all of them and brings the agent all the way back in 36. Those 36 have one change too many, leave out a third one, or are wrong about how two changes work together. The wrong names include those for causes of three changes, where it should have declined.
<!-- /confirmed-wrong -->

I set two goals before the run, and checked them for every kind of regression at every budget:

<!-- goals -->
- **At most 5% false accusations when nothing regressed:** met in 30 of 30 checks. The worst was 1 of 200, in "none, 15% crashes".
- **At least 90% of named culprits right:** met in 94 of 99 checks. Missed: "either, drops add up" at the smallest budget, 40 of 46; "either, on different tasks" at the smallest budget, 24 of 51; "either, on different tasks" at the middle budget, 122 of 161; "either, on different tasks" at the largest budget, 159 of 199; "either, one hides a weaker one" at the smallest budget, 64 of 72.
<!-- /goals -->

These worlds are simulated. They show how the search behaves, not how often real agents break this way.

### Real containers, scripted agent

The same comparison through Docker. The agent is a script with a planted weakness, and every trial really passes its config to a container. Each cell is one run with at most 96 trials: the grade and the trials it took. One run per case shows that the path from YAML to container works, not how often a method is right. For that, see the share in brackets: the same run without Docker, on 200 other seeds.

<!-- containers -->
| Planted cause | Blamebox | Leave one out, Fisher test | Add one in, Fisher test | Delta debugging, then look for a second cause |
| --- | --: | --: | --: | --: |
| One, a skill | right, 28 (100%) | right, 96 (98%) | right, 96 (98%) | right, 48 (98%) |
| One, an MCP server | right, 40 (100%) | right, 96 (98%) | right, 96 (100%) | wrong, 48 (100%) |
| Both together, model and prompt | right, 32 (100%) | right, 96 (96%) | can't tell, 96 (0%) | can't tell, 96 (46%) |
| Either alone, version or setting | right, 56 (98%) | can't tell, 96 (0%) | right, 96 (99%) | half, 60 (96%) |
| Nothing regressed | right, 32 (100%) | right, 96 (99%) | right, 96 (99%) | right, 24 (99%) |
| Does not start, version | right, 24 (100%) | right, 96 (100%) | right, 96 (100%) | right, 54 (100%) |
<!-- /containers -->

### A real agent

Claude Code 2.1.358 with Claude Haiku 5.5, on 12 small tasks that need a team's house rules. The tasks don't state the rules. The config does, in the prompt, a skill or an MCP server. Seven cases hide one or two harmful changes among four or five harmless ones. In the eighth, nothing is broken.

Every planted change was first measured alone, in a run of its own with 60 trials per config, and only counts if that run shows the drop. Then Blamebox searched three times per case, with new trials and the default limits of `blamebox run`. [The plan](bench/study/study.toml) was committed before both, after a pilot of 120 trials.

<!-- study -->
| What was planted | Drop alone | Drop in company | Answers | Trials |
| --- | --: | --: | --: | --: |
| An outdated prompt section on amounts and dates | 65 [50, 76] | 65 [50, 76] | 3 right | 85 |
| An outdated skill for CSV exports | 32 [19, 44] | 33 [20, 46] | 3 right | 140 |
| An MCP server with an outdated handbook | 64 [50, 75] | 65 [50, 76] | 3 right | 84 |
| A limit of 2 turns | 68 [54, 79] | 75 [61, 84] | 3 right | 92 |
| A prompt section that makes it ask for approval | 15 [5, 26] | 0 [-7, 7] | 3 missed | 48 |
| The log format gone from the prompt and from a skill, where one is enough | 40 [26, 53] | 40 [26, 53] | 3 right | 148 |
| The turn limit and the approval section, each enough to do harm | 68 [54, 79] and 15 [5, 26] | 80 [66, 88] | 3 half | 89 |
| Nothing, only seven changes that should not matter |  | -2 [-9, 5] | 3 right | 48 |
<!-- /study -->

Drops are in points of the pass rate, with a 95% interval. "Alone" is the good config plus the planted change. "In company" is the whole bad config, with the harmless changes too. Except for its last row, that column comes from [a follow-up](bench/study/followup.toml) that I added after seeing the first answers. It changes no grade.

The same two goals as above:

<!-- study-summary -->
- **No accusation when nothing regressed:** met, 0 in 3 searches.
- **At least 90% of named culprits right:** missed, 15 of 18, or 83%. The check confirmed 18 of them, the 3 half answers included.

A search took 92 trials and $0.22 on average, checking included. The whole study cost $8.60.
<!-- /study-summary -->

<!-- study-misses -->
**By its plan, the study missed the second goal, and the fault may lie in the plan.** All answers that weren't right involve the prompt section that makes the agent ask for approval. I had measured its harm alone and assumed that it does the same harm among other changes. That isn't so. Where it was the only culprit, the whole bad config passed 59 of 60 trials, and the good one 59 of 60. There was no drop to find, and Blamebox said "no regression". Where the turn limit was planted too, taking that limit out of the bad config leaves a drop of 7 [-2, 16] points, which could be chance. Taking the approval section out leaves 77 [63, 85]. Blamebox named only the turn limit. I found this out after the results, so the grades stay as planned.
<!-- /study-misses -->

Eight cases on one agent, one cheap model and small tasks are few. The three searches of a case use the same configs, so they aren't independent evidence either. The study shows that the search works on a real agent, not how often.

## Where a simpler method wins

<!-- nothing-regressed -->
**When nothing regressed, delta debugging says so sooner.** At the three budgets it settles on "no regression" in 92%, 96% and 99% of those cases, and Blamebox in 71%, 89% and 97%. It can stop right after comparing good with bad.
<!-- /nothing-regressed -->

<!-- behind -->
**Case by case, some simpler method is often ahead.** Taking the best of the seven for each kind of case, which nobody could know beforehand: 18 of 43 at the smallest budget (6 with one culprit, 11 with none, 1 with a pair); 14 of 43 at the middle budget (2 with one culprit, 11 with none, 1 with a pair); 9 of 43 at the largest budget (2 with one culprit, 6 with none, 1 with a pair). [docs/results.md](docs/results.md) has every case.
<!-- /behind -->

<!-- blatant -->
**On a blatant regression with one culprit, any method will do.** When the pass rate falls from 95% to 20%, all four methods in the table above are right at least 97.5% of the time. Blamebox only saves trials: 33 on average, against 55 for delta debugging and 96 for the fixed designs.
<!-- /blatant -->

## How it works

1. It lists what could have happened. Nothing regressed, though one change may need another. One change did it. Two changes did it, together or each on its own. Or it was something bigger, which it won't name.
2. Every result moves the probability of each explanation. Tasks can be easy or hard, and a regression may leave some alone.
3. The next trials are those that should teach the most about the cause per dollar.
4. It stops when one explanation is at least 97% likely, or when the budget is gone.
5. It checks the culprit with new trials, until the answer is clear.

[docs/methods.md](docs/methods.md) explains the maths in plain words, including where it fails.

## Limits

- At most 12 changes. With more, split the difference first.
- Small drops take many trials. A drop of 10 points can cost more to find than it is worth.
- It assumes that the agent stays the same during a run. A provider that changes the model behind a name breaks that.

<!-- weak-spots -->
Two kinds of regression are easy to get wrong. When two culprits hurt different tasks, Blamebox named only one of them in 14%, 20% and 20% of those cases at the three budgets. When a single task of 12 breaks, it said that nothing regressed in 10%, 12% and 14%.
<!-- /weak-spots -->

<!-- three-changes -->
Causes of three or more changes are declined, not found. In the benchmark, Blamebox named something anyway in 4.5%, 6.3% and 6.7% of such cases at the three budgets.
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
| [Simulated benchmark](bench/results/simulated.json) | `uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json` | `f6bfba6` |
| [Wrong names that the check confirmed](bench/results/confirmed_wrong.json) | `uv run python bench/confirmed_wrong.py` | `0152b56` |
| [Container benchmark](bench/results/container.json) | `uv run python -m blamebox.containerbench bench/container.toml --out runs/container --save bench/results/container.json` | `f6bfba6` |
| [The same without Docker, 200 seeds](bench/results/container_rehearsal.json) | `uv run python -m blamebox.containerbench bench/container.toml --rehearse 200 --save bench/results/container_rehearsal.json` | `f6bfba6` |
| [Real agent, pilot](bench/results/study_pilot.json) | `uv run python -m blamebox.study bench/study/study.toml truth --repeats 1 --max-dollars 3 --save runs/study/pilot.json --out runs/study` | `57342c1` |
| [Real agent, each planted change alone](bench/results/study_truth.json) | `uv run python -m blamebox.study bench/study/study.toml truth --out runs/study --max-dollars 29 --save bench/results/study_truth.json` | `ef5e7d3` |
| [Real agent, the searches](bench/results/study_search.json) | `uv run python -m blamebox.study bench/study/study.toml search --out runs/study --max-dollars 29 --save bench/results/study_search.json` | `ef5e7d3` |
| [Real agent, the whole bad configs](bench/results/study_followup.json) | `uv run python -m blamebox.study bench/study/followup.toml followup --out runs/study --max-dollars 29 --save bench/results/study_followup.json` | `5353eec` |
<!-- /sources -->

On a busy laptop with 12 cores, the simulated benchmark takes about half an hour and the container benchmark took an hour and three quarters. Neither needs an API key. The four runs of the real agent do. They took about eight hours in all, and need `docker build -t blamebox-study-base:1 bench/study/base` first. Their trials are in [`bench/results/study_logs`](bench/results/study_logs). The settings of the simpler methods come from `bench/tune.py` and `bench/tune_container.py`, on seeds the benchmarks don't use.

## Development

```sh
uv run pytest                               # the tests
uv run pytest -m docker                     # a few real trials in Docker
uv run python tests/check_planted_bugs.py   # plants bugs and checks that the tests notice
uv run ruff check && uv run mypy
```

[LAB_NOTES.md](LAB_NOTES.md) lists what went wrong on the way and why. `prototype/` holds the two throwaway sketches this started from.

Apache-2.0. See [LICENSE](LICENSE).
