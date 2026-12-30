# The simulated benchmark, case by case

Each cell is "right / wrong" over 200 worlds. The rest is "can't tell". For each case and budget, the
other column is whichever of the seven simpler methods did best there, by right minus wrong, with the
settings tuned for exactly that. Nobody could pick it beforehand, so this is a hard comparison on
purpose. The better of the two is bold.

The cases are defined in [`bench/simulated.toml`](../bench/simulated.toml), with the budgets: at most
120, 240 and 480 trials for 8 changes and 12 tasks. Every method has its own row per case in
[`bench/results/simulated.json`](../bench/results/simulated.json).

This is the fifth held-out run, on new seeds like each one before it. The notes at the top of the
plan file say what changed between the runs, and why.

<!-- every-case -->
| Case | Blamebox, smallest | best other, smallest | Blamebox, middle | best other, middle | Blamebox, largest | best other, largest |
| --- | --: | --: | --: | --: | --: | --: |
| either, clear drop | **44% / 0.5%** | 0% / 0.0% | **90% / 0.5%** | 82% / 15.0% | **98% / 0.5%** | 98% / 1.5% |
| either, drift and crashes | **20% / 0.5%** | 0% / 0.0% | **78% / 1.0%** | 64% / 22.5% | **94% / 1.0%** | 91% / 3.0% |
| either, drops add up | **20% / 3.0%** | 0% / 0.0% | **79% / 4.5%** | 37% / 7.5% | **94% / 5.0%** | 91% / 5.5% |
| either, few tasks | **20% / 2.5%** | 38% / 37.5% | **64% / 3.0%** | 73% / 20.5% | **94% / 3.0%** | 92% / 4.5% |
| either, hard tasks | **35% / 0.0%** | 0% / 2.0% | **86% / 0.0%** | 60% / 23.0% | **100% / 0.0%** | 92% / 3.0% |
| either, of 12 changes | **63% / 1.0%** | 16% / 15.0% | **96% / 1.0%** | 77% / 17.0% | **98% / 1.0%** | 98% / 0.5% |
| either, on different tasks | 12% / 13.5% | **0% / 0.0%** | **61% / 19.5%** | 31% / 11.5% | 80% / 20.0% | **78% / 11.0%** |
| either, one hides a weaker one | **32% / 4.0%** | 0% / 0.0% | **81% / 4.0%** | 60% / 37.5% | **94% / 4.0%** | 90% / 9.5% |
| none | 76% / 0.0% | **100% / 0.0%** | 94% / 0.0% | **97% / 0.0%** | **100% / 0.0%** | 100% / 0.0% |
| none, 15% crashes | 70% / 0.0% | **98% / 0.0%** | 89% / 0.0% | **98% / 1.0%** | 96% / 0.5% | **99% / 0.0%** |
| none, but one needs another | 78% / 0.5% | **96% / 0.0%** | 95% / 0.5% | **98% / 1.0%** | 100% / 0.5% | **100% / 0.0%** |
| none, but two need each other | 76% / 0.0% | **92% / 0.0%** | 96% / 0.0% | **98% / 0.5%** | **100% / 0.0%** | 100% / 0.0% |
| none, few tasks | 66% / 0.0% | **95% / 1.5%** | 86% / 0.0% | **98% / 0.5%** | 98% / 0.0% | **99% / 0.0%** |
| none, hard tasks | 33% / 0.0% | **88% / 0.0%** | 58% / 0.0% | **96% / 0.0%** | 83% / 0.0% | **98% / 0.0%** |
| none, lumpy tasks | 64% / 0.0% | **92% / 0.0%** | 86% / 0.0% | **98% / 0.0%** | 96% / 0.0% | **98% / 0.0%** |
| none, many bad batches | 55% / 0.0% | **94% / 0.0%** | 80% / 0.0% | **98% / 0.5%** | 94% / 0.0% | **100% / 0.0%** |
| none, of 12 changes | 84% / 0.0% | **96% / 0.0%** | 96% / 0.0% | **99% / 0.0%** | **99% / 0.0%** | 98% / 0.0% |
| none, one change helps | **100% / 0.0%** | 100% / 0.0% | **100% / 0.0%** | 100% / 0.0% | **100% / 0.0%** | 100% / 0.0% |
| none, slow drift | 75% / 0.0% | **97% / 0.0%** | 93% / 0.0% | **94% / 0.0%** | **98% / 0.0%** | 98% / 0.0% |
| none, sudden jump | 76% / 0.0% | **96% / 1.0%** | 92% / 0.0% | **95% / 0.0%** | **99% / 0.0%** | 99% / 0.0% |
| one of 12 changes | **83% / 0.5%** | 84% / 3.0% | **98% / 0.5%** | 94% / 1.5% | **100% / 0.5%** | 98% / 1.0% |
| one, 15% crashes | 56% / 0.0% | **60% / 1.5%** | **91% / 0.0%** | 90% / 4.0% | **98% / 0.0%** | 96% / 0.0% |
| one, beside one that needs another | 58% / 2.0% | **70% / 4.0%** | **92% / 2.0%** | 90% / 4.0% | **98% / 2.0%** | 96% / 0.0% |
| one, beside two that need each other | 50% / 0.5% | **70% / 4.0%** | **94% / 1.0%** | 90% / 4.0% | **99% / 1.0%** | 96% / 0.0% |
| one, breaks a single task | **43% / 10.5%** | 0% / 57.5% | **82% / 12.5%** | 41% / 40.0% | **85% / 14.0%** | 84% / 14.5% |
| one, breaks two tasks | **92% / 1.0%** | 36% / 20.0% | **98% / 1.0%** | 91% / 7.5% | **99% / 1.0%** | 98% / 0.5% |
| one, clear drop | **73% / 0.5%** | 71% / 1.5% | **92% / 0.5%** | 94% / 3.0% | **100% / 0.5%** | 97% / 0.5% |
| one, easy tasks | **45% / 1.5%** | 36% / 10.5% | **90% / 1.5%** | 81% / 8.0% | **98% / 1.5%** | 94% / 0.5% |
| one, few tasks | 36% / 1.5% | **77% / 6.5%** | 71% / 1.5% | **92% / 3.5%** | 90% / 1.5% | **95% / 1.0%** |
| one, half the tasks untouched | **52% / 3.0%** | 36% / 17.0% | **82% / 3.5%** | 74% / 14.0% | **94% / 3.5%** | 88% / 4.5% |
| one, hard tasks | 32% / 0.0% | **55% / 2.5%** | 67% / 1.5% | **84% / 6.0%** | **92% / 2.0%** | 94% / 5.5% |
| one, hidden by a helpful change | **55% / 2.0%** | 51% / 8.0% | **88% / 2.5%** | 74% / 16.5% | **94% / 4.0%** | 86% / 7.0% |
| one, lumpy tasks | 32% / 1.5% | **38% / 7.0%** | **72% / 1.5%** | 74% / 9.0% | **94% / 1.5%** | 90% / 4.5% |
| one, slow drift | **70% / 0.5%** | 64% / 2.0% | **89% / 0.5%** | 90% / 5.0% | **96% / 0.5%** | 97% / 1.0% |
| one, small drop | **7% / 2.5%** | 14% / 15.5% | **24% / 3.0%** | 28% / 14.5% | 62% / 4.0% | **74% / 7.5%** |
| one, some bad batches | **62% / 0.0%** | 61% / 5.0% | **88% / 0.5%** | 86% / 3.0% | **97% / 0.5%** | 96% / 1.5% |
| one, sudden jump | **64% / 0.5%** | 66% / 3.0% | **86% / 0.5%** | 88% / 4.5% | **96% / 0.5%** | 94% / 0.0% |
| together, clear drop | **52% / 1.0%** | 45% / 22.0% | **93% / 1.0%** | 85% / 9.0% | **98% / 1.0%** | 98% / 1.5% |
| together, drift and crashes | **36% / 0.5%** | 31% / 29.5% | **82% / 0.5%** | 74% / 11.5% | **96% / 0.5%** | 94% / 3.0% |
| together, few tasks | **28% / 1.5%** | 48% / 23.0% | 66% / 1.5% | **82% / 8.0%** | **92% / 1.5%** | 90% / 3.5% |
| together, hard tasks | **14% / 0.0%** | 0% / 2.0% | **64% / 0.5%** | 57% / 25.0% | **94% / 0.5%** | 88% / 4.0% |
| together, of 12 changes | **78% / 0.0%** | 48% / 22.5% | **100% / 0.0%** | 80% / 14.5% | **100% / 0.0%** | 97% / 1.0% |
| together, uneven tasks | **22% / 0.5%** | 0% / 14.5% | **72% / 1.0%** | 43% / 36.5% | **96% / 2.0%** | 70% / 19.0% |
<!-- /every-case -->

## The same scoring with a fixed set of trials

These three methods choose their trials beforehand and weigh the results with Blamebox's maths. The
gap to Blamebox is what choosing each trial adds. Each cell is right / wrong, then the average number
of trials.

Careful, with settings that kept mistakes at or under 5% on other seeds:

<!-- our-scoring -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 52% / 1.3%, 99 | 83% / 1.7%, 131 | 95% / 1.8%, 148 |
| Leave one out, our scoring | 29% / 4.3%, 122 | 57% / 4.4%, 244 | 79% / 4.2%, 489 |
| Add one in, our scoring | 22% / 4.7%, 122 | 47% / 5.8%, 244 | 71% / 5.5%, 489 |
| Random mixes, our scoring | 22% / 4.4%, 122 | 48% / 4.8%, 244 | 68% / 6.2%, 489 |
<!-- /our-scoring -->

Guessing, with settings for the most right minus wrong. Blamebox names whatever leads:

<!-- our-scoring-guessing -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 77% / 5.9%, 99 | 93% / 3.1%, 131 | 97% / 2.1%, 148 |
| Leave one out, our scoring | 49% / 16.9%, 122 | 68% / 10.5%, 244 | 78% / 3.3%, 489 |
| Add one in, our scoring | 34% / 10.7%, 122 | 64% / 15.3%, 244 | 75% / 7.6%, 489 |
| Random mixes, our scoring | 41% / 11.3%, 122 | 57% / 8.4%, 244 | 74% / 8.8%, 489 |
<!-- /our-scoring-guessing -->

## Causes that Blamebox does not name

Here the right answer is to decline. Each cell is the share of worlds where it named the wrong thing
/ where it said that nothing had regressed. These cases are not in any total.

<!-- declined -->
| Case | Smallest budget | Middle budget | Largest budget |
| --- | --: | --: | --: |
| three, any one is enough | 2.0% / 0.0% | 5.0% / 0.0% | 5.5% / 0.0% |
| three, only all together | 2.5% / 0.0% | 3.5% / 0.0% | 4.0% / 0.0% |
| three, tangled | 9.0% / 0.0% | 10.5% / 0.0% | 10.5% / 0.0% |
<!-- /declined -->
