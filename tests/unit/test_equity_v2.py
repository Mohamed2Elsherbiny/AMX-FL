from __future__ import annotations

import math
import random

import pytest

from amxfl.evaluation import (
    DEFAULT_THRESHOLD,
    PARTICIPANTS,
    STRESS_TEST_VERSION,
    TOKEN_EQUITY_METRIC_VERSION,
    apply_rar_equity_v2,
    generate_group,
    lowest_contributor,
    run_equity_stress_v2,
    token_weighted_entropy_v2,
)


def _close(actual: float, expected: float, tol: float = 1e-9) -> bool:
    return abs(actual - expected) <= tol


def _turn(name: str, text: str, role: str = "learner") -> dict[str, str]:
    return {"name": name, "text": text, "role": role}


def test_token_weighted_entropy_v2_balanced_and_silent_roster() -> None:
    balanced = [
        _turn("Alice", "one two"),
        _turn("Bob", "three four"),
    ]
    assert _close(token_weighted_entropy_v2(balanced, ("Alice", "Bob")), 1.0)

    silent = [
        _turn("Alice", "one two"),
        _turn("Alice", "three four"),
        _turn("Bob", "five"),
    ]
    tokens = (2 + 2 + 1)
    expected = 0.0
    for count in (4, 1, 0):
        if count:
            p = count / tokens
            expected -= p * math.log2(p)
    expected /= math.log2(3)
    assert _close(
        token_weighted_entropy_v2(silent, ("Alice", "Bob", "Carlos")), expected
    )
    assert _close(
        token_weighted_entropy_v2(
            [_turn("Alice", "one", role="tutor"), _turn("Bob", "two")],
            ("Alice", "Bob"),
        ),
        0.0,
    )
    assert _close(
        token_weighted_entropy_v2(
            [_turn("Alice", "one"), _turn("Outsider", "two")], ("Alice", "Bob")
        ),
        0.0,
    )
    assert token_weighted_entropy_v2([], ("Alice", "Bob")) == 0.0
    assert token_weighted_entropy_v2([], ("Alice",)) is None


def test_lowest_contributor_and_apply_rar_equity_v2() -> None:
    transcript = [
        _turn("Alice", " ".join(["word"] * 40)),
        _turn("Bob", "one two three"),
        _turn("Carlos", "one two"),
    ]
    assert lowest_contributor(transcript, ("Alice", "Bob", "Carlos")) == "Carlos"
    assert lowest_contributor(transcript, PARTICIPANTS) == "Diana"
    rng = random.Random(7)
    before, after, intervened, target = apply_rar_equity_v2(transcript, rng, threshold=0.85)
    assert intervened is True
    assert target == "Diana"
    assert before < 0.85
    assert after > before
    rng2 = random.Random(7)
    before2, after2, intervened2, target2 = apply_rar_equity_v2(transcript, rng2)
    assert (before2, after2, intervened2, target2) == (before, after, intervened, target)

    balanced = [
        _turn("Alice", "one two"),
        _turn("Bob", "three four"),
        _turn("Carlos", "five six"),
        _turn("Diana", "seven eight"),
    ]
    before_b, after_b, intervened_b, target_b = apply_rar_equity_v2(
        balanced, random.Random(1)
    )
    assert intervened_b is False
    assert target_b is None
    assert _close(before_b, 1.0) and _close(after_b, 1.0)


def test_run_equity_stress_v2_is_deterministic_and_versioned() -> None:
    first = run_equity_stress_v2(n_groups=8, seed=123, group_seed_base=50)
    second = run_equity_stress_v2(n_groups=8, seed=123, group_seed_base=50)
    assert first == second
    assert first["schema_version"] == "2.0.0"
    assert first["metric"] == TOKEN_EQUITY_METRIC_VERSION == "equity_token_metric@2.0.0"
    assert first["stress_test_version"] == STRESS_TEST_VERSION == "2.0.0"
    assert first["n_groups"] == 8
    assert len(first["per_group"]) == 8
    assert 0 <= first["n_intervened"] <= 8
    assert "synthetic" in first["simulation_note"].lower()
    assert "stipulated" in first["simulation_note"].lower()
    assert first["threshold"] == DEFAULT_THRESHOLD

    third = run_equity_stress_v2(n_groups=8, seed=124, group_seed_base=50)
    assert third != first

    with pytest.raises(ValueError):
        run_equity_stress_v2(n_groups=0)
    with pytest.raises(ValueError):
        run_equity_stress_v2(threshold=1.5)


def test_generate_group_is_deterministic_with_expected_roster() -> None:
    first = generate_group(2025)
    second = generate_group(2025)
    assert first == second
    assert {turn["name"] for turn in first}.issubset(set(PARTICIPANTS))
    assert all(turn["role"] == "learner" for turn in first)
    assert 14 <= len(first) <= 20
