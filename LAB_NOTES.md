# Lab notes

Non-obvious failures, newest last. `[DATE] WHAT FAILED → WHY → CORRECT APPROACH`

- [2026-12-29] An "either one" pair of unequal strength was named as a single change in about 40% of worlds → the model only knew pairs whose members do equal damage → give that explanation four shapes (equal, first weaker, second weaker, adding up) and sum them.
- [2026-12-29] Causes like "A, and also B or C" were blamed on one change in 80% of worlds → none of the explanations described them, so the closest wrong one won → keep every shape of three-change cause in the search as one explanation that is never named.
- [2026-12-29] Tuning the simpler methods for right verdicts alone picked the lowest threshold on offer every time → guessing is free under that metric → tune and compare on right minus wrong.
- [2026-12-29] Fixed designs scored with our maths never got past 92.3% certainty, whatever the number of trials → adding one change at a time cannot rule out "A alone, or B and C together" → a design has to be able to separate the explanations before more repeats can help. Give those designs their own threshold.
- [2026-12-29] The determinism test passed with a global random state planted in the engine → its history had one clear best trial, so the tie-break never ran → test ties with a history full of ties.
- [2026-12-30] A change that stops the agent from starting was never found: 178 of 200 trials went to one config that always crashed → a crash teaches the main search nothing, so the config stayed as interesting as before → ask "did it run?" as a second question with the same maths, and let it pick the trials while it is open.
- [2026-12-30] A failed copy into the container counted as a task the agent failed → Harbor calls a grade valid for exception types it does not know, while also advising to retry them → count a grade only if the agent finished or failed in a way that is its own doing.
- [2026-12-30] Every trial took 10 seconds longer than its work → the container's main process ignores the polite stop signal, so Docker waits out its grace period → `STOPSIGNAL SIGKILL` in the task images.
- [2026-12-30] Two type errors got past the check script → `mypy | tail` returns the exit code of `tail` → `set -o pipefail` in every script that decides something.
- [2026-12-30] The crash report said 98% in its headline and 28% on its card → the headline came from the "did it run?" question and the card from the main one → one report answers one question, all the way down.
- [2026-12-30] Marks in the report's table showed through left of its pinned column on phones → browsers ignore a cell's shadow when borders are collapsed → `border-collapse: separate`.
- [2026-12-30] Adding a prompt section at the end listed the section before it as "reworded, 16 → 16 words" → a section owned the blank line after it, and the last one has none → drop blank lines around sections and put them back when joining. Found by writing the study's configs, not by a test.
- [2026-12-30] A trial of an edited config could take over the log entry of an older one → names were only made unique among trials with the same cache key → count up until the name is free.
