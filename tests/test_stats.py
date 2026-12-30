"""Checked against published values, so no statistics package is needed."""

import pytest

from blamebox.stats import difference, fisher_worse, paired_difference, wilson


def test_fisher_on_the_lady_tasting_tea() -> None:
    # Fisher's own example: 3 of 4 cups right gives p = 17/70, all 4 right gives 1/70.
    assert fisher_worse(1, 4, 3, 4) == pytest.approx(17 / 70)
    assert fisher_worse(0, 4, 4, 4) == pytest.approx(1 / 70)


def test_fisher_is_one_sided() -> None:
    assert fisher_worse(9, 10, 1, 10) > 0.999
    assert fisher_worse(1, 10, 9, 10) < 0.001


def test_fisher_without_data_proves_nothing() -> None:
    assert fisher_worse(0, 0, 5, 10) == 1


def test_fisher_refuses_impossible_counts() -> None:
    with pytest.raises(ValueError, match="passes"):
        fisher_worse(5, 4, 1, 4)


def test_wilson_matches_published_values() -> None:
    assert wilson(0, 10) == pytest.approx((0, 0.2775), abs=1e-4)
    assert wilson(5, 10) == pytest.approx((0.2366, 0.7634), abs=1e-4)
    assert wilson(0, 0) == (0, 1)


def test_paired_difference() -> None:
    mean, low, high = paired_difference([1, 1, 0, 1], [0, 1, 0, 0])
    # gaps 1, 0, 0, 1: mean 0.5, sample deviation 0.57735, standard error 0.288675
    assert (mean, low, high) == pytest.approx((0.5, 0.5 - 0.5658, 0.5 + 0.5658), abs=1e-4)
    with pytest.raises(ValueError, match="equally long"):
        paired_difference([1], [])


def test_a_drop_and_its_interval_match_published_values() -> None:
    """Newcombe (1998), method 10, example (a): 56/70 against 48/80 gives 0.0524 to 0.3339."""
    drop, low, high = difference(48, 80, 56, 70)
    assert drop == pytest.approx(0.2)
    assert (low, high) == pytest.approx((0.0524, 0.3339), abs=1e-4)


def test_a_drop_from_nothing_is_no_information() -> None:
    drop, low, high = difference(0, 0, 0, 0)
    assert low <= -0.99
    assert high >= 0.99
    assert drop == 0
