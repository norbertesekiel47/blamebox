# The simulated benchmark, case by case

Each cell is "right / wrong" over 200 worlds. The rest is "can't tell". For each case and budget, the
other column is whichever of the seven simpler methods did best there, by right minus wrong. Nobody
could pick it beforehand, so this is a hard comparison on purpose. The better of the two is bold.

The cases are defined in [`bench/simulated.toml`](../bench/simulated.toml), with the budgets: at most
120, 240 and 480 trials for 8 changes. Every method has its own row per case in
[`bench/results/simulated.json`](../bench/results/simulated.json).

This is the fourth held-out run, on new seeds like each one before it. The notes at the top of the
plan file say what changed between the runs, and why.

<!-- every-case -->
| Case | Blamebox, smallest | best other, smallest | Blamebox, middle | best other, middle | Blamebox, largest | best other, largest |
| --- | --: | --: | --: | --: | --: | --: |
| either, clear drop | **50% / 1.0%** | 31% / 30.0% | **90% / 1.5%** | 72% / 22.0% | 97% / 1.5% | **98% / 1.0%** |
| either, drift and crashes | **30% / 1.0%** | 0% / 0.0% | **73% / 1.0%** | 52% / 30.0% | **95% / 1.0%** | 90% / 4.5% |
| either, drops add up | **21% / 1.0%** | 0% / 0.0% | **79% / 2.0%** | 50% / 14.0% | **96% / 2.0%** | 94% / 2.5% |
| either, hard tasks | **44% / 0.0%** | 0% / 1.5% | **88% / 0.0%** | 60% / 17.0% | **96% / 0.0%** | 94% / 3.0% |
| either, of 12 changes | **71% / 0.5%** | 14% / 12.0% | **98% / 0.5%** | 76% / 18.0% | **99% / 0.5%** | 98% / 0.5% |
| either, on different tasks | **12% / 9.5%** | 0% / 0.0% | **63% / 14.5%** | 42% / 27.5% | 84% / 16.5% | **84% / 8.5%** |
| either, one hides a weaker one | **31% / 7.5%** | 0% / 0.0% | **77% / 9.5%** | 67% / 30.5% | 89% / 9.5% | **90% / 9.0%** |
| none | 72% / 0.0% | **98% / 0.0%** | 93% / 0.0% | **98% / 0.0%** | 98% / 0.0% | **100% / 0.0%** |
| none, 15% crashes | 62% / 0.0% | **94% / 0.0%** | 81% / 0.5% | **98% / 0.0%** | 92% / 0.5% | **99% / 0.0%** |
| none, but two need each other | 74% / 0.0% | **90% / 0.0%** | 98% / 0.5% | **98% / 0.5%** | 100% / 0.5% | **100% / 0.0%** |
| none, hard tasks | 25% / 0.0% | **87% / 0.0%** | 52% / 0.5% | **92% / 0.0%** | 84% / 0.5% | **95% / 1.0%** |
| none, lumpy tasks | 68% / 0.0% | **90% / 0.0%** | 85% / 0.0% | **96% / 0.0%** | 95% / 0.0% | **99% / 0.0%** |
| none, many bad batches | 46% / 1.0% | **92% / 0.0%** | 72% / 2.0% | **96% / 0.0%** | 86% / 2.0% | **99% / 0.5%** |
| none, of 12 changes | 76% / 0.5% | **95% / 0.0%** | 91% / 0.5% | **100% / 0.0%** | 98% / 0.5% | **99% / 0.0%** |
| none, one change helps | **100% / 0.0%** | 100% / 0.0% | **100% / 0.0%** | 100% / 0.0% | **100% / 0.0%** | 100% / 0.0% |
| none, slow drift | 71% / 0.0% | **94% / 0.0%** | 91% / 0.0% | **96% / 0.0%** | **100% / 0.0%** | 99% / 1.0% |
| none, sudden jump | 74% / 0.0% | **91% / 0.5%** | 93% / 0.0% | **97% / 0.0%** | 97% / 0.0% | **98% / 1.0%** |
| one of 12 changes | 80% / 0.5% | **84% / 2.0%** | 96% / 0.5% | **98% / 0.0%** | **100% / 0.5%** | 98% / 0.0% |
| one, 15% crashes | 62% / 0.0% | **64% / 1.5%** | **90% / 0.0%** | 89% / 0.0% | **98% / 0.0%** | 98% / 1.0% |
| one, breaks a single task | **46% / 12.5%** | 0% / 56.0% | **80% / 13.5%** | 44% / 34.5% | 84% / 14.5% | **84% / 11.5%** |
| one, breaks two tasks | **91% / 1.0%** | 42% / 25.5% | **98% / 1.0%** | 86% / 6.0% | **99% / 1.0%** | 98% / 1.5% |
| one, clear drop | **72% / 0.0%** | 76% / 4.5% | **95% / 0.0%** | 90% / 0.5% | **100% / 0.0%** | 98% / 1.0% |
| one, easy tasks | **45% / 2.0%** | 52% / 15.0% | **92% / 2.0%** | 82% / 8.5% | 98% / 2.0% | **98% / 0.5%** |
| one, half the tasks untouched | **56% / 1.0%** | 44% / 14.0% | **86% / 1.0%** | 74% / 15.5% | **97% / 1.0%** | 92% / 3.5% |
| one, hard tasks | 32% / 0.5% | **54% / 1.0%** | 70% / 0.5% | **79% / 2.0%** | **92% / 1.0%** | 93% / 4.0% |
| one, hidden by a helpful change | **60% / 2.0%** | 60% / 5.0% | **89% / 3.0%** | 85% / 9.5% | 96% / 3.5% | **97% / 2.5%** |
| one, lumpy tasks | **39% / 0.5%** | 46% / 9.0% | **84% / 0.5%** | 75% / 8.5% | **96% / 1.0%** | 93% / 2.5% |
| one, slow drift | 64% / 0.0% | **68% / 2.0%** | 89% / 0.0% | **92% / 2.0%** | **98% / 0.0%** | 98% / 2.0% |
| one, small drop | 7% / 4.5% | **21% / 14.0%** | **25% / 5.0%** | 37% / 20.0% | 65% / 6.0% | **76% / 7.5%** |
| one, some bad batches | 50% / 0.0% | **62% / 1.5%** | 84% / 0.0% | **86% / 1.5%** | **98% / 0.0%** | 96% / 0.5% |
| one, sudden jump | **66% / 0.0%** | 66% / 1.5% | **88% / 0.0%** | 90% / 2.5% | **100% / 0.0%** | 96% / 1.0% |
| together, clear drop | **48% / 0.0%** | 47% / 21.0% | **94% / 0.5%** | 82% / 10.5% | **99% / 0.5%** | 98% / 0.0% |
| together, drift and crashes | **36% / 1.0%** | 28% / 21.5% | **79% / 1.0%** | 72% / 14.5% | **96% / 1.5%** | 89% / 4.5% |
| together, hard tasks | **16% / 0.5%** | 0% / 1.5% | **60% / 1.0%** | 58% / 24.5% | **92% / 1.5%** | 84% / 9.5% |
| together, of 12 changes | **73% / 0.0%** | 40% / 20.0% | **98% / 0.0%** | 84% / 7.5% | **99% / 0.0%** | 95% / 1.5% |
| together, uneven tasks | **26% / 1.0%** | 0% / 9.5% | **74% / 1.5%** | 46% / 39.0% | **94% / 1.5%** | 78% / 11.5% |
<!-- /every-case -->

## The same scoring with a fixed set of trials

These three methods choose their trials beforehand and weigh the results with Blamebox's maths. The
gap to Blamebox is what choosing each trial adds. Each cell is right / wrong, then the average number
of trials.

<!-- our-scoring -->
| Method | At most 120 trials | At most 240 | At most 480 |
| --- | --: | --: | --: |
| **Blamebox** | 53% / 1.4%, 102 | 83% / 1.8%, 135 | 94% / 2.0%, 152 |
| Leave one out, our scoring | 46% / 15.1%, 125 | 66% / 11.1%, 251 | 78% / 2.8%, 501 |
| Add one in, our scoring | 40% / 13.1%, 125 | 66% / 14.9%, 251 | 80% / 4.4%, 501 |
| Random mixes, our scoring | 46% / 10.8%, 125 | 65% / 9.9%, 251 | 78% / 5.5%, 501 |
<!-- /our-scoring -->

## Causes that Blamebox does not name

Here the right answer is to decline. Each cell is the share of worlds where it named the wrong thing
/ where it said that nothing had regressed. In the first case one change is to blame, next to
two others that need each other. These cases are not in any total.

<!-- declined -->
| Case | Smallest budget | Middle budget | Largest budget |
| --- | --: | --: | --: |
| one, beside two that need each other | 3.0% / 0.0% | 4.0% / 0.0% | 4.0% / 0.0% |
| three, any one is enough | 4.0% / 0.0% | 4.0% / 0.0% | 4.0% / 0.0% |
| three, only all together | 2.0% / 0.0% | 3.0% / 0.0% | 3.0% / 0.0% |
| three, tangled | 4.0% / 0.0% | 6.0% / 0.0% | 6.0% / 0.0% |
<!-- /declined -->
