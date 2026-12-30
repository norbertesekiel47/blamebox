"""The few classical statistics the project needs, written out so there is no scipy to install."""

from math import comb, sqrt

Z95 = 1.959963984540054
LOOKS = (Z95, 2.178, 2.289, 2.361, 2.413, 2.453, 2.485, 2.512)
"""How wide a 95% interval has to be, in standard errors, if someone looks at it up to 1, 2, 3...
times and stops as soon as it is clear. Pocock's constants, from group sequential trials in
medicine. With the usual 1.96 and six looks, pure noise would seem clear in 15% of cases."""


def fisher_worse(passed: int, total: int, passed_ref: int, total_ref: int) -> float:
    """One-sided Fisher exact test: the chance of a pass count this low if both groups were equal.

    Given how many trials passed overall, how often would the first group get this few or fewer?
    """
    if not (0 <= passed <= total and 0 <= passed_ref <= total_ref):
        raise ValueError("passes must be between 0 and the number of trials")
    all_passed = passed + passed_ref
    everyone = total + total_ref
    lowest = max(0, all_passed - total_ref)
    ways = sum(comb(total, k) * comb(total_ref, all_passed - k) for k in range(lowest, passed + 1))
    return ways / comb(everyone, all_passed)


def wilson(hits: int, total: int, z: float = Z95) -> tuple[float, float]:
    """95% interval for a proportion. Behaves at 0% and 100%, where the textbook one does not."""
    if total == 0:
        return 0.0, 1.0
    p = hits / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z / (1 + z * z / total) * sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return max(0.0, centre - half), min(1.0, centre + half)


def difference(
    hits: int, total: int, hits_ref: int, total_ref: int, z: float = Z95
) -> tuple[float, float, float]:
    """How far the first rate is below the reference, with Newcombe's 95% interval.

    It combines two Wilson intervals, so it holds up with few trials and with rates near 0 or 1.
    """
    if not total or not total_ref:
        return 0.0, -1.0, 1.0
    p, ref = hits / total, hits_ref / total_ref
    (low, high), (ref_low, ref_high) = wilson(hits, total, z), wilson(hits_ref, total_ref, z)
    drop = ref - p
    return (
        drop,
        drop - sqrt((ref - ref_low) ** 2 + (high - p) ** 2),
        drop + sqrt((ref_high - ref) ** 2 + (p - low) ** 2),
    )


def paired_difference(a: list[int], b: list[int], z: float = Z95) -> tuple[float, float, float]:
    """Mean of a - b with a 95% interval, for two methods scored on the same worlds."""
    if len(a) != len(b) or not a:
        raise ValueError("need two equally long, non-empty lists")
    n = len(a)
    gaps = [x - y for x, y in zip(a, b, strict=True)]
    mean = sum(gaps) / n
    spread = sqrt(sum((g - mean) ** 2 for g in gaps) / max(n - 1, 1) / n)
    return mean, mean - z * spread, mean + z * spread
