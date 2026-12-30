# Blamebox

Your coding agent got worse after you changed several things at once. Which change did it?

Work in progress. The search engine and its simulated benchmark exist; the container runner does not yet.

## Simulated benchmark

25 kinds of simulated world, 200 held-out worlds each: 18 with a planted cause of one or two changes, 7 where nothing regressed. The three groups of columns are budgets: at most 120, 240 and 480 trials with 8 changes. "Wrong" is a wrong culprit, an accusation when nothing regressed, or "no regression" when something had. The rest is "can't tell".

| Method | Right | Wrong | Trials | Right | Wrong | Trials | Right | Wrong | Trials |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| **Blamebox** | 45% | 0.6% | 108 | 75% | 0.7% | 153 | 90% | 0.8% | 190 |
| Leave one out, Fisher test | 35% | 19.4% | 128 | 49% | 14.4% | 255 | 63% | 10.5% | 511 |
| Add one in, Fisher test | 38% | 20.5% | 128 | 52% | 12.1% | 255 | 68% | 6.2% | 511 |
| Delta debugging | 25% | 3.0% | 126 | 37% | 14.6% | 232 | 63% | 26.0% | 364 |
| Delta debugging, then look for a second cause | 25% | 1.9% | 126 | 56% | 13.0% | 196 | 74% | 11.2% | 383 |
| Leave one out, our scoring | 48% | 10.8% | 128 | 67% | 9.8% | 255 | 77% | 2.6% | 511 |
| Add one in, our scoring | 48% | 17.5% | 128 | 67% | 9.6% | 255 | 78% | 3.1% | 511 |
| Random mixes, our scoring | 49% | 10.1% | 128 | 69% | 10.6% | 255 | 79% | 7.6% | 511 |

Where it does not win: when nothing regressed, Blamebox is slow to say so. It settles on "no regression" in 18%, 42% and 75% of those worlds, and delta debugging in 88%, 94% and 98%.

Where it missed its own goal of 90% of names right: two kinds of unequal "either one" pair at the smallest budget, with 84% (32 of 38) and 89% (76 of 85).

These worlds are simulated. They show how the search behaves, not how often real agents regress this way.

Command: `uv run python -m blamebox.simbench bench/simulated.toml --out bench/results/simulated.json` (3.5 minutes with 8 processes). Commit: `f80bc32`. Cases, budgets and metrics were committed before the held-out run. The simpler methods got their best settings from `bench/tune.py`, on separate seeds.

```sh
uv sync
uv run pytest                                  # the tests
uv run python tests/check_planted_bugs.py      # shows that the important tests can fail
```
