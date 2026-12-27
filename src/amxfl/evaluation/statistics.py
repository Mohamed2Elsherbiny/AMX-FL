"""Deterministic statistics helpers for versioned evaluation v2.

All functions use only the Python standard library so versioned benchmark
analyses can be reproduced offline without SciPy/NumPy. Missing labels are
represented as ``None`` and are never treated as a label category.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence

Z_95 = 1.959963984540054


def wilson_interval(
    successes: int, total: int, *, z: float = Z_95
) -> tuple[float, float]:
    """Wilson score confidence interval as fractions in [0, 1]."""
    if total < 0 or successes < 0 or successes > total:
        raise ValueError("successes must satisfy 0 <= successes <= total")
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    z2 = z * z
    denominator = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denominator
    half_width = (
        z * math.sqrt(p * (1.0 - p) / total + z2 / (4.0 * total * total))
    ) / denominator
    return (max(0.0, center - half_width), min(1.0, center + half_width))


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value on discordant pair counts b and c."""
    if b < 0 or c < 0:
        raise ValueError("discordant counts must be non-negative")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(b, c) + 1))
    return min(1.0, (2.0 * tail) / (2**n))


def cohen_kappa(pairs: Iterable[tuple[str | None, str | None]]) -> float | None:
    """Nominal Cohen's kappa over complete pairs; missing pairs are skipped."""
    valid = [
        (a, b)
        for a, b in pairs
        if a is not None and b is not None and a != "" and b != ""
    ]
    n = len(valid)
    if n == 0:
        return None
    categories = sorted({a for pair in valid for a in pair})
    observed = sum(1 for a, b in valid if a == b) / n
    counts_a = Counter(a for a, _ in valid)
    counts_b = Counter(b for _, b in valid)
    expected = sum(
        (counts_a[category] / n) * (counts_b[category] / n)
        for category in categories
    )
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return (observed - expected) / (1.0 - expected)


def krippendorff_alpha_nominal(
    units: Iterable[Sequence[str | None]],
) -> tuple[float | None, int]:
    """Krippendorff's alpha (nominal) with missing values ignored.

    Returns ``(alpha, units_used)``. Units with fewer than two non-missing
    ratings are skipped. If all pairable ratings share one category, alpha is
    reported as 1.0 (perfect agreement) with the used-unit count.
    """
    pairable: list[list[str]] = []
    for unit in units:
        values = [value for value in unit if value is not None and value != ""]
        if len(values) >= 2:
            pairable.append(values)
    if not pairable:
        return None, 0
    categories = sorted({value for unit in pairable for value in unit})
    if len(categories) < 2:
        return 1.0, len(pairable)
    index = {category: i for i, category in enumerate(categories)}
    size = len(categories)
    coincidence = [[0.0 for _ in range(size)] for _ in range(size)]
    for unit in pairable:
        counts = Counter(unit)
        m = len(unit)
        for a, count_a in counts.items():
            for b, count_b in counts.items():
                if a == b:
                    pairs = count_a * (count_a - 1)
                else:
                    pairs = count_a * count_b
                if pairs:
                    coincidence[index[a]][index[b]] += pairs / (m - 1)
    total = sum(sum(row) for row in coincidence)
    if total <= 0:
        return None, len(pairable)
    observed_disagreement = total - sum(
        coincidence[i][i] for i in range(size)
    )
    marginals = [sum(row) for row in coincidence]
    expected_disagreement = (
        (total * total - sum(value * value for value in marginals))
        / (total - 1.0)
        if total > 1.0
        else 0.0
    )
    if expected_disagreement <= 0.0:
        return (1.0 if observed_disagreement <= 0.0 else 0.0), len(pairable)
    return 1.0 - (observed_disagreement / expected_disagreement), len(pairable)


def quantile(values: Sequence[float], fraction: float) -> float:
    """Linear-interpolated quantile (NumPy default / type 7)."""
    if not values:
        raise ValueError("quantile requires at least one value")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in [0, 1]")
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def aggregate_numeric(values: Sequence[float]) -> dict[str, float]:
    """Population summary with mean, median, SD, min, max, and high quantiles."""
    if not values:
        raise ValueError("aggregate_numeric requires at least one value")
    ordered = [float(value) for value in values]
    n = len(ordered)
    mean = sum(ordered) / n
    sorted_values = sorted(ordered)
    if n % 2 == 1:
        median = sorted_values[n // 2]
    else:
        median = (sorted_values[n // 2 - 1] + sorted_values[n // 2]) / 2.0
    variance = sum((value - mean) ** 2 for value in ordered) / n
    return {
        "mean": round(mean, 4),
        "median": round(median, 4),
        "sd": round(math.sqrt(variance), 4),
        "min": round(min(ordered), 4),
        "max": round(max(ordered), 4),
        "p90": round(quantile(ordered, 0.90), 4),
        "p95": round(quantile(ordered, 0.95), 4),
    }
