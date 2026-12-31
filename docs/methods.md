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
| no regression, but one change needs another | the one without the other | 5%, split over the pairs |
| one change | that change, whatever two others do to each other | 45%, split over the changes |
| two changes, only together | both | 12.5%, split over the pairs |
| two changes, either is enough | at least one | 12.5%, split over the pairs |
| something bigger | some tangle of three changes | 5% |

The starting shares are a judgement, not a measurement: one culprit is the most common story, and
pairs are common enough to look for.

Three details matter more than they look. Each was added after watching the search fail without it:

- **Either-one pairs come in five shapes.** One member can do half the damage of the other, or each
  can do half and the two add up. With only the equal shape, unequal pairs were blamed on the
  stronger member alone in about 40% of simulated worlds. In the fifth shape the two hurt different
  tasks: on each task the harm comes from the first, the second or both. Without it, such a pair was
  never found, and one of the two was named with 97% confidence.
- **A change can need another one.** Say the bad config adds a server, and a skill that calls it. Both
  configs work, but the skill without the server breaks the agent. This is not a regression, and yet
  half of all mixes are broken. Without this explanation, the search blamed the skill. The need can
  also go both ways. Either way, Blamebox says that nothing got worse and that the two belong
  together. If you know about such a pair, `--tie` makes it one change from the start.
- **That can happen next to a real culprit.** Now the bad config is broken by its model, and the
  skill still breaks the good config when it comes alone. So "either the model or the skill" fits
  the check that most people would do: good plus each of them is broken. What tells them apart is a
  mix with the skill, the server and the good model. It works, so the skill is innocent. "One change"
  therefore includes every world where two others need each other, with 8% of its starting share.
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
- **Some tasks are untouched.** Usually each task has a 15% chance that the regression does not reach
  it. A broken mix that passes there is no longer a contradiction. There is also a narrow kind of
  regression, with a starting share of 20%, that leaves each task alone with a chance of 85% and does
  a lot of damage to the rest. That is the change that breaks one task and nothing else.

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
because a tiny drop would look the same. So Blamebox asks a question it can answer: how likely is a
drop that matters? That is one of at least 10 points on average over the tasks, or of more than 50
points on any one of them. When it is less than 10% likely, and good and bad have both run at least
twice on every task, Blamebox says that nothing got worse. The bar is lower than for blame, because
clearing a config by mistake costs less than blaming the wrong change.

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
- the good config, against bad minus the culprit. *Is anything else wrong?*

The check goes in rounds. A round is the four configs, once on every task. After each round Blamebox
looks, and it stops when the culprit is confirmed or shown not to be alone, or after six rounds.

Looking several times has a price. With the usual 95% interval and six looks, pure noise would seem
clear in about 15% of cases, because each look is another chance to be fooled. Medical trials that may
stop early have the same problem, and Blamebox uses one of their answers, Pocock's: make every
interval wider, here by a quarter, so that all six looks together are wrong 5% of the time. A clear
drop ends the check after a round or two all the same. A small one now gets the trials it needs.

Each comparison gets such an interval (built on Newcombe's, which stays sensible with 12 trials and
with pass rates of 0% or 100%). Confirmed means that the first two are clearly above zero and the third is not.
If the third is, the culprit does harm but it is not alone, and the report says so. If only one of the
first two is, the culprit is partly confirmed, and the report says which half is missing.

The headline follows from this. "It was" is kept for a confirmed culprit. "Part of it was" means that
something else is wrong too, "It was probably" that half is missing, and "It may have been" that
neither comparison shows a clear drop.

The check spreads its trials over all tasks. A culprit that breaks one task out of twelve moves the
average by 8 points at most, which 72 trials per config cannot show. Then the check says "not
confirmed", and points to the tasks where the search saw the damage. Running again with only those
tasks settles it.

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

**Pairs where either one is enough are the hardest supported case.** When one member hides most of what
the other does, the stronger one alone explains nearly everything. When the two hurt different tasks,
the second can go unnoticed until enough trials land on its tasks. The benchmark has the numbers per
case.

**A regression in one or two tasks is easy to miss.** The search looks at every task at least twice
before it clears a config. A task that often fails anyway can still hide the damage.

**It holds back.** On small budgets the explanation in front is often right long before it reaches 97%.
Blamebox then says "can't tell" and shows the lead, marked as one. The benchmark has a version that
names the lead when it is more likely right than wrong. On the smallest budget it is right far more
often, and wrong more often. The README compares it with simpler methods that are free to guess too.

**On blatant regressions with one cause, any method will do.** If the pass rate falls from 95% to 20%,
few repeats are needed, and halving the list of changes works too. When nothing regressed, delta
debugging is cheaper, since it stops right after comparing good with bad.

**Causes of three or more changes are declined, not found.** Neither are three separate culprits. The
one exception is a single culprit next to two changes of which one or both need the other. A pair of
culprits next to two such changes is four changes, and beyond the list. In a test with 240 such
worlds and 480 trials each, Blamebox found the pair in 59 and named one half of it in 48. In 119 it
said "can't tell", in 13 that nothing had got worse, and in one it blamed the wrong pair. If you know
that two changes belong together, `--tie` makes them one, and the difficulty is gone.

**It assumes that trials do not affect each other and that the agent stays the same.** If the model
behind the name changes during the run, or the provider is slower at night, that can look like an
effect. The trials of a batch are spread over tasks, which helps. The worst case is failures that come
in batches, such as four trials at once hitting a rate limit that Harbor grades as failures. The
benchmark includes slow drift, sudden jumps and bad batches to show how much each costs.

**It assumes that a change does the same kind of harm everywhere.** A change that helps on half of the
tasks and hurts on the other half breaks that. It can be blamed for the tasks it hurts, or cleared
because the average did not move. In a reviewer's test with 100 such worlds, it was blamed in 51 and
cleared in 36.

**It explains the drop between your two configs, and nothing else.** A change can do harm alone and none
next to the others. In the real-agent study, a prompt section that asks for approval cost 15 points when
it was the only change. Among five harmless changes the drop was gone, and Blamebox said that nothing
had got worse. That is true of the bad config, and no help if you later take over that section alone.

**It needs tasks that the good config can pass.** If good fails everywhere, there is nothing to lose.
Four tasks is about the least that works. More tasks with fewer repeats beats the reverse.

**The probabilities are only as good as the starting shares and the grid.** 97% means 97% *if* the
world looks like the assumptions. That is why the benchmark includes worlds that break them, and why
the culprit is checked with new trials.

**Twelve changes is the limit.** The list of mixes doubles with every change. With more, split the
difference by hand.
