from __future__ import annotations

import math

import pytest

from amxfl.evaluation import (
    aggregate_numeric,
    cohen_kappa,
    krippendorff_alpha_nominal,
    mcnemar_exact,
    quantile,
    wilson_interval,
)


def _close(actual: float, expected: float, tol: float = 1e-9) -> bool:
    return abs(actual - expected) <= tol


def test_wilson_interval_bounds_and_edges() -> None:
    assert wilson_interval(0, 0) == (0.0, 0.0)
    assert wilson_interval(0, 10)[0] == 0.0
    assert _close(wilson_interval(0, 10)[1], 0.2775327996, 1e-6)
    assert _close(wilson_interval(10, 10)[1], 1.0)
    assert _close(wilson_interval(10, 10)[0], 0.7224672004, 1e-6)
    lower, upper = wilson_interval(50, 100)
    assert lower < 0.5 < upper
    assert _close(lower, 0.4038315388, 1e-6)
    assert _close(upper, 0.5961684612, 1e-6)
    for bad in ((-1, 1), (2, 1), (0, -1)):
        with pytest.raises(ValueError):
            wilson_interval(*bad)


def test_mcnemar_exact_values() -> None:
    assert mcnemar_exact(0, 0) == 1.0
    assert _close(mcnemar_exact(0, 6), 2 / 64)
    assert mcnemar_exact(6, 0) == mcnemar_exact(0, 6)
    assert mcnemar_exact(10, 10) == 1.0
    assert mcnemar_exact(1, 6) == 0.125
    assert mcnemar_exact(1, 6) == mcnemar_exact(6, 1)
    with pytest.raises(ValueError):
        mcnemar_exact(-1, 2)


def test_cohen_kappa_skips_missing_labels_never_treats_empty_as_category() -> None:
    valid_pairs = [("a", "a"), ("a", "a"), ("a", "a"), ("a", "b"), ("b", "a")]
    with_missing = [
        *valid_pairs,
        (None, "a"),
        ("a", None),
        ("", "b"),
        ("a", ""),
        (None, None),
    ]
    assert _close(cohen_kappa(valid_pairs), -0.25)
    assert _close(cohen_kappa(with_missing), -0.25)
    assert cohen_kappa([(None, "a"), ("", "")]) is None
    assert cohen_kappa([]) is None
    # All observed/expected marginals in one category yields 1.0, not 0/0.
    assert cohen_kappa([("a", "a"), ("a", "a")]) == 1.0
    assert _close(cohen_kappa([("a", "b"), ("b", "a")]), -1.0)


def test_krippendorff_alpha_nominal_known_example_and_missing() -> None:
    units = (("a", "a"), ("a", "b"), ("b", "b"))
    alpha, used = krippendorff_alpha_nominal(units)
    assert used == 3
    assert _close(alpha, 4 / 9, 1e-12)

    with_missing = (
        ("a", "a"),
        ("a", "b"),
        ("b", "b"),
        (None, "a"),
        ("a", None),
        ("", "b"),
    )
    alpha_missing, used_missing = krippendorff_alpha_nominal(with_missing)
    assert used_missing == 3
    assert _close(alpha_missing, alpha, 1e-12)

    alpha_one, used_one = krippendorff_alpha_nominal((("a", "a"), ("a", None)))
    assert alpha_one == 1.0
    assert used_one == 1
    alpha_none, used_none = krippendorff_alpha_nominal(((None, "a"), ("", None)))
    assert alpha_none is None
    assert used_none == 0


def test_quantile_and_aggregate_numeric() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert quantile(values, 0.0) == 1.0
    assert quantile(values, 0.25) == 1.75
    assert quantile(values, 0.5) == 2.5
    assert _close(quantile(values, 0.9), 3.7)
    assert quantile(values, 1.0) == 4.0
    assert quantile([5.0], 0.9) == 5.0
    with pytest.raises(ValueError):
        quantile([], 0.5)
    with pytest.raises(ValueError):
        quantile([1.0], 1.5)

    summary = aggregate_numeric(values)
    assert summary == {
        "mean": 2.5,
        "median": 2.5,
        "sd": round(math.sqrt(1.25), 4),
        "min": 1.0,
        "max": 4.0,
        "p90": 3.7,
        "p95": 3.85,
    }
    single = aggregate_numeric([7.0])
    assert single["mean"] == 7.0
    assert single["sd"] == 0.0
    assert single["median"] == 7.0
    with pytest.raises(ValueError):
        aggregate_numeric([])
