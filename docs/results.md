# The simulated benchmark, case by case

Each cell is "right / wrong" over 200 worlds. The rest is "can't tell". For each case and budget, the
other column is whichever of the seven simpler methods did best there, by right minus wrong. Nobody
could pick it beforehand, so this is a hard comparison on purpose. The better of the two is bold.

The cases are defined in [`bench/simulated.toml`](../bench/simulated.toml), with the budgets: at most
120, 240 and 480 trials for 8 changes. Every method has its own row per case in
[`bench/results/simulated.json`](../bench/results/simulated.json).

This is the third held-out run. The second one flattered Blamebox: a new rule for "no regression" had
brought a threshold that was never tuned for the simpler methods that share its scoring. They were
tuned again and everything was run on new seeds. The notes at the top of the plan file say what
changed between the runs, and why.

<!-- every-case -->
| Case | Blamebox, smallest | best other, smallest | Blamebox, middle | best other, middle | Blamebox, largest | best other, largest |
| --- | --: | --: | --: | --: | --: | --: |
| either, clear drop | **52% / 0.0%** | 36% / 31.0% | **96% / 0.0%** | 88% / 8.5% | **99% / 0.0%** | 99% / 0.0% |
| either, drift and crashes | **36% / 0.0%** | 0% / 0.5% | **79% / 0.0%** | 65% / 25.5% | **98% / 0.0%** | 92% / 5.0% |
| either, drops add up | **16% / 2.0%** | 0% / 0.0% | **82% / 2.0%** | 58% / 24.5% | **98% / 2.0%** | 93% / 5.0% |
| either, hard tasks | **45% / 0.5%** | 18% / 15.0% | **90% / 0.5%** | 66% / 17.0% | **98% / 0.5%** | 96% / 2.0% |
| either, of 12 changes | **76% / 0.5%** | 17% / 15.0% | **98% / 0.5%** | 70% / 9.5% | **100% / 0.5%** | 98% / 0.5% |
| either, one hides a weaker one | **30% / 7.5%** | 0% / 0.0% | **82% / 8.0%** | 66% / 33.0% | **92% / 8.0%** | 90% / 9.5% |
| none | 69% / 0.0% | **99% / 0.0%** | 85% / 0.0% | **98% / 0.0%** | 92% / 0.0% | **100% / 0.0%** |
| none, 15% crashes | 62% / 0.0% | **97% / 0.0%** | 84% / 0.0% | **98% / 0.5%** | 92% / 0.0% | **99% / 0.0%** |
| none, hard tasks | 24% / 1.0% | **89% / 0.0%** | 49% / 1.5% | **94% / 1.5%** | 77% / 1.5% | **99% / 0.0%** |
| none, lumpy tasks | 64% / 0.0% | **96% / 0.0%** | 86% / 0.0% | **98% / 0.5%** | 96% / 0.0% | **100% / 0.0%** |
| none, of 12 changes | 80% / 0.0% | **100% / 0.0%** | 93% / 0.0% | **98% / 0.5%** | 98% / 0.5% | **100% / 0.0%** |
| none, one change helps | 100% / 0.0% | **100% / 0.0%** | **100% / 0.0%** | 100% / 0.0% | **100% / 0.0%** | 100% / 0.0% |
| none, slow drift | 74% / 0.0% | **96% / 0.0%** | 88% / 0.0% | **95% / 0.5%** | 96% / 0.0% | **99% / 0.0%** |
| none, sudden jump | 68% / 0.0% | **96% / 0.0%** | 88% / 0.0% | **96% / 0.0%** | 96% / 0.0% | **99% / 0.0%** |
| one of 12 changes | 86% / 0.0% | **88% / 0.0%** | 96% / 0.0% | **98% / 1.0%** | **100% / 0.0%** | 98% / 0.0% |
| one, 15% crashes | 66% / 0.5% | **69% / 1.0%** | 92% / 0.5% | **95% / 1.0%** | **100% / 0.5%** | 98% / 0.5% |
| one, clear drop | 75% / 0.5% | **77% / 1.0%** | 95% / 0.5% | **96% / 0.5%** | **100% / 0.5%** | 98% / 0.5% |
| one, easy tasks | **52% / 1.5%** | 50% / 13.5% | **90% / 1.5%** | 88% / 6.0% | **98% / 1.5%** | 97% / 1.0% |
| one, half the tasks untouched | **61% / 5.0%** | 40% / 18.0% | **84% / 5.5%** | 75% / 13.5% | **94% / 5.5%** | 90% / 9.5% |
| one, hard tasks | 42% / 1.0% | **67% / 2.0%** | 77% / 1.0% | **82% / 0.5%** | **96% / 1.0%** | 96% / 3.0% |
| one, hidden by a helpful change | **68% / 2.5%** | 62% / 5.0% | **92% / 4.0%** | 86% / 6.5% | 96% / 4.5% | **98% / 2.0%** |
| one, lumpy tasks | **48% / 1.0%** | 46% / 11.0% | **80% / 1.0%** | 81% / 8.0% | **98% / 1.0%** | 95% / 2.5% |
| one, slow drift | **75% / 0.5%** | 70% / 2.5% | 92% / 0.5% | **94% / 1.5%** | **98% / 0.5%** | 96% / 1.0% |
| one, small drop | **8% / 3.0%** | 16% / 16.5% | 30% / 4.0% | **54% / 16.5%** | **71% / 4.5%** | 72% / 8.5% |
| one, sudden jump | 66% / 0.5% | **76% / 0.5%** | 89% / 1.0% | **96% / 1.0%** | **98% / 1.0%** | 98% / 1.5% |
| together, clear drop | **54% / 0.0%** | 46% / 23.5% | **92% / 0.0%** | 84% / 9.5% | **98% / 0.0%** | 98% / 2.5% |
| together, drift and crashes | **34% / 1.0%** | 30% / 24.0% | **80% / 1.0%** | 60% / 20.5% | **93% / 1.0%** | 90% / 9.0% |
| together, hard tasks | **13% / 1.0%** | 0% / 1.0% | **62% / 3.0%** | 52% / 26.5% | **90% / 3.0%** | 88% / 10.5% |
| together, of 12 changes | **70% / 0.0%** | 42% / 22.0% | **96% / 0.0%** | 80% / 10.0% | **99% / 0.0%** | 98% / 2.0% |
| together, uneven tasks | **22% / 1.5%** | 0% / 11.0% | **74% / 2.0%** | 38% / 35.5% | **94% / 2.0%** | 80% / 20.0% |
<!-- /every-case -->
