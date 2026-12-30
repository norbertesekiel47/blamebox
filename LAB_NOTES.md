# Lab notes

Non-obvious failures, newest last. `[DATE] WHAT FAILED → WHY → CORRECT APPROACH`

- [2026-12-29] An "either one" pair of unequal strength was named as a single change in about 40% of worlds → the model only knew pairs whose members do equal damage → give that explanation four shapes (equal, first weaker, second weaker, adding up) and sum them.
- [2026-12-29] Causes like "A, and also B or C" were blamed on one change in 80% of worlds → none of the explanations described them, so the closest wrong one won → keep every shape of three-change cause in the search as one explanation that is never named.
- [2026-12-29] Tuning the simpler methods for right verdicts alone picked the lowest threshold on offer every time → guessing is free under that metric → tune and compare on right minus wrong.
- [2026-12-29] Fixed designs scored with our maths never got past 92.3% certainty, whatever the number of trials → adding one change at a time cannot rule out "A alone, or B and C together" → a design has to be able to separate the explanations before more repeats can help. Give those designs their own threshold.
- [2026-12-29] The determinism test passed with a global random state planted in the engine → its history had one clear best trial, so the tie-break never ran → test ties with a history full of ties.
