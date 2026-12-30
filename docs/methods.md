# How Blamebox decides

This page explains the maths in plain words, in the order the code runs it. The search is two files:
[`explanations.py`](../src/blamebox/explanations.py) lists what could have happened, and
[`engine.py`](../src/blamebox/engine.py) weighs it. Where it fails is [at the end](#where-it-fails).

## The problem

You have a good config and a bad one. They differ in, say, six things. Each thing can be taken from
either side, so there are 2⁶ = 64 mixes to try, and one of them already works and one does not.

An agent does not pass the same task every time, so one trial says little. A mix that failed once
may be broken or unlucky. Trials cost money. So the question is which trials to run, and when the
results are strong enough to blame something.

## What could have happened

Blamebox keeps a list of explanations and a probability for each:

| Explanation | A mix is broken when it has | Starting share |
|---|---|---|
| no regression | nothing | 20% |
| one change | that change | 45%, split over the changes |
| two changes, only together | both | 12.5%, split over the pairs |
| two changes, either is enough | at least one | 12.5%, split over the pairs |
| something bigger | some tangle of three changes | 10% |

The starting shares are a judgement, not a measurement: one culprit is the most common story, and
pairs are common enough to look for.

Two details matter more than they look:

- **Either-one pairs come in four shapes.** One member can do half the damage of the other, or each
  can do half and the two add up. With only the equal shape, unequal pairs were blamed on the
  stronger member alone in about 40% of simulated worlds.
- **"Something bigger" is there so that it can win.** Blamebox never names three changes. But if
  that explanation were missing, a three-change cause would be pinned on whichever pair fits least
  badly. With it on the list, the probability goes there and Blamebox declines.

## From results to probabilities

Suppose a mix passes a task 1 time in 4. How well does "the model did it" explain that? It depends on
how hard the task is and how much the model hurts there, and both are unknown.

Blamebox does not guess them. It goes through a grid of possible difficulties and possible drops,
works out how likely the results are at each point, and averages. That average is the score of the
explanation on that task. The result is ordinary Bayes: starting share times score, scaled so that
everything adds up to 100%.

Three assumptions are built into the grid:

- **Tasks differ.** Each has its own difficulty. A task that always fails, or that nothing breaks,
  ends up counting for little by itself.
- **The damage is similar across tasks, not equal.** All tasks share a typical drop. A clear drop on
  one task makes a drop on the next one more believable.
- **Some tasks are untouched.** Each task has a 15% chance that the regression does not reach it. A
  broken mix that passes there is no longer a contradiction.

The unit is log-odds, which is why a drop of 2 can mean 88% to 50% on an easy task and 50% to 12% on
a hard one. Pass rates near 0 or 1 cannot move by a fixed number of points, and log-odds respect that.

## Which trials to run next

First, good and bad once on every task. That shows which tasks can tell them apart at all.

After that, every possible trial gets a value:

> how much it should teach about the cause × how likely that mix is to run at all ÷ what it should cost

**How much it should teach** is the difference between two kinds of doubt. Take how unsure we are of
the result now. Subtract how unsure we would be if someone told us the cause. A trial where every explanation
predicts "pass" teaches nothing. Nor does a task that is a coin flip whatever the cause: we are unsure
now, and would stay unsure. The best trials are those where the likely explanations disagree. This is
called mutual information, and maximising it is close to asking the best yes-or-no question.

**What it should cost** is learned during the run, from which tasks are long and which changes make
trials dearer.

The best mix is picked for each task, and the best four tasks run side by side.

## When to stop

A culprit is named when both are true:

1. Its probability is at least 97%.
2. The results are at least 20 times likelier if something regressed than if nothing did.

The second rule is separate because the first can be met by elimination. If nothing much fits, bad
luck may still leave one explanation ahead.

"No regression" has its own rule. No number of trials can show that two configs are exactly alike,
because a tiny drop would look the same. So Blamebox asks a question it can answer: how likely is it
that the bad config passes at least 10 points less often? When that falls below 10%, it says that
nothing got worse. The bar is lower than for blame, because clearing a config by mistake costs less
than blaming the wrong change.

While "no regression" is the most likely explanation, it runs only good and bad. Asking *what* is
wrong is a waste as long as probably nothing is.

If the trials or dollars run out first, the answer is "can't tell". The best lead is shown and marked
as a lead. You can raise the limit and carry on from there.

## When the agent does not start

A crash says nothing about pass rates, so crashed trials never move the probabilities above. That
leaves a hole. A change that stops the agent from starting gives no results at all, so the search
would keep paying for the mix that never runs.

So once three trials have crashed, Blamebox asks a second question with the same maths, putting "it
ran" in place of "it passed". While that question is open, it picks the trials. It can end with "with
this change the agent crashes instead of finishing". Random crashes do not get blamed, for the same
reason that a few failed tasks do not.

If eight trials crash and none has finished, it stops. The setup is broken, not the agent.

## Checking the answer

The search stops when something looks guilty, so its own trials make the culprit look worse than it
is. This is the winner's curse: whatever you pick for being extreme is on average less extreme.

So the size of the drop comes only from new trials, never used in the search:

- the good config, against good plus the culprit. *Does it do the damage?*
- the bad config, against bad minus the culprit. *Does removing it repair things?*

Each comparison gets a 95% interval (Newcombe's, which stays sensible with 12 trials and with pass
rates of 0% or 100%). Confirmed means that both intervals are above zero. Only one means partly
confirmed, and the report says which half is missing. The two halves answer different questions. Say
adding it breaks the good config, but removing it does not repair the bad one. Then something else is
probably wrong too.

## Money and crashes

Before a trial starts, its expected cost is set aside. It starts only if everything spent, plus
everything set aside for running trials, still fits. If a trial turns out dearer than any before, the
amount set aside goes up. So the cap can be passed only by the surprise in trials already running.

Everything in a run's log counts against its limits, whether or not the search still needs it.

Each trial writes a line before it starts and one when it ends. After a crash, the search runs again
from the beginning. Given the same results it asks for the same trials, finds them in the file, and
carries on where it stopped. A trial that started but never finished counts as paid.

## Where it fails

**Small drops need many trials, and very small ones are ignored.** At 15 or 20 points, a hundred
trials can be too few for anyone, and Blamebox then says "can't tell". Below 10 points, it is built to
say that nothing got worse.

**Unequal either-one pairs are the hardest supported case.** When one member hides most of what the
other does, the stronger one alone explains nearly everything. The benchmark has the numbers per case.

**It holds back.** On small budgets the explanation in front is often right long before it reaches 97%.
Blamebox then says "can't tell" and shows the lead, marked as one. The benchmark has a row for a
version that names the lead when it is more likely right than wrong, called "best guess". It is right
more often, and wrong more often.

**On blatant regressions with one cause, any method will do.** If the pass rate falls from 95% to 20%,
few repeats are needed, and halving the list of changes works too. When nothing regressed, delta
debugging is cheaper, since it stops right after comparing good with bad.

**Causes of three or more changes are declined, not found.** Neither are three separate culprits.

**It assumes that trials do not affect each other and that the agent stays the same.** If the model
behind the name changes during the run, or the provider is slower at night, that can look like an
effect. The trials of a batch are spread over tasks, which helps. The benchmark includes slow drift and
sudden jumps to show how much this costs.

**It assumes that a change does the same kind of harm everywhere.** A change that helps on half of the
tasks and hurts on the other half breaks that. It can be blamed for the tasks it hurts, or cleared
because the average did not move. In a reviewer's test with 100 such worlds, it was blamed in 51 and
cleared in 36.

**It needs tasks that the good config can pass.** If good fails everywhere, there is nothing to lose.
Four tasks is about the least that works. More tasks with fewer repeats beats the reverse.

**The probabilities are only as good as the starting shares and the grid.** 97% means 97% *if* the
world looks like the assumptions. That is why the benchmark includes worlds that break them, and why
the culprit is checked with new trials.

**Twelve changes is the limit.** The list of mixes doubles with every change. With more, split the
difference by hand, or treat a group of changes as one.
