"""Corrected synthetic multi-party equity stress-test (metric v2).

The synthetic scenario is a mechanism demonstration, not evidence from human
learners. Compared with v1: every roster participant remains in the denominator
(including zero-token participants), tutor turns are excluded from learner
participation, and the metric version is explicit.
"""
from __future__ import annotations

import math
import random
import statistics
from collections.abc import Iterable, Sequence
from typing import Any

TOKEN_EQUITY_METRIC_VERSION = "equity_token_metric@2.0.0"
STRESS_TEST_VERSION = "2.0.0"
DEFAULT_THRESHOLD = 0.85

PARTICIPANTS = ("Alice", "Bob", "Carlos", "Diana")

DOMINANT = (
    "I think the answer is obvious, we just apply the formula directly and we get the result immediately.",
    "Let me explain the whole thing again from the beginning so everyone follows my reasoning step by step.",
    "Actually the way I see it, the entire problem reduces to one computation that I already did in my head.",
    "We should go with my approach; I've considered all the cases and this is clearly the most efficient path.",
)
SILENT = ("Ok.", "I agree.", "Sure.", "Maybe.", "I think so.")
MISCONCEPTION = (
    "Don't we just add all the numbers together to get the total?",
    "I think we multiply here because bigger is always the answer.",
    "Isn't the percentage just the first number we see in the problem?",
)
BALANCED = (
    "Could we check whether that step matches the condition in the problem?",
    "I am not sure the formula applies directly here; let us verify.",
    "What if we re-read what the question is actually asking for?",
)
EQUITY_INTERVENTION = (
    "{name}, we haven't heard your thoughts yet -- how would you approach this step?"
)
INVITED_RESPONSE = (
    "Thinking about it, I believe we first isolate the commission before taking the percentage, so the order of operations matters here.",
    "If I look at the condition again, the total should only include the people the problem lists, so we should not double count.",
    "I would re-derive the questionable step: the percentage applies to the earnings, not the raw sales amount.",
)


def token_weighted_entropy_v2(
    turns: Iterable[dict[str, Any]],
    participant_ids: Sequence[str] = PARTICIPANTS,
    *,
    excluded_roles: frozenset[str] = frozenset({"tutor", "moderator", "system"}),
) -> float | None:
    """Normalized token-weighted Shannon entropy with explicit roster handling.

    All listed participants stay in the denominator even with zero tokens.
    Non-learner roles and speakers outside the roster are not counted.
    Returns ``None`` when fewer than two participants are in the roster.
    """
    roster = tuple(participant_ids)
    if len(roster) < 2:
        return None
    tokens = {participant: 0 for participant in roster}
    roster_set = set(roster)
    for turn in turns:
        role = str(turn.get("role", "learner"))
        if role in excluded_roles:
            continue
        name = str(turn.get("name", ""))
        if name not in roster_set:
            continue
        tokens[name] += len(str(turn.get("text", "")).split())
    total = sum(tokens.values())
    if total == 0:
        return 0.0
    entropy = 0.0
    for count in tokens.values():
        if count > 0:
            probability = count / total
            entropy -= probability * math.log2(probability)
    return entropy / math.log2(len(roster))


def _stable_entropy(
    turns: Iterable[dict[str, Any]],
    participant_ids: Sequence[str] = PARTICIPANTS,
) -> float:
    value = token_weighted_entropy_v2(turns, participant_ids)
    assert value is not None
    return value


def generate_group(seed: int) -> list[dict[str, Any]]:
    """Generate one deterministic synthetic 4-party dominance transcript."""
    rng = random.Random(seed)
    roles = {
        "Alice": DOMINANT,
        "Bob": BALANCED,
        "Carlos": MISCONCEPTION,
        "Diana": SILENT,
    }
    weights = {"Alice": 0.5, "Bob": 0.25, "Carlos": 0.18, "Diana": 0.07}
    names = list(weights.keys())
    population = [weights[name] for name in names]
    transcript: list[dict[str, Any]] = []
    n_turns = rng.randint(14, 20)
    for index in range(n_turns):
        speaker = rng.choices(names, weights=population, k=1)[0]
        transcript.append(
            {
                "name": speaker,
                "role": "learner",
                "text": rng.choice(roles[speaker]),
                "ts": float(index),
            }
        )
    return transcript


def lowest_contributor(
    turns: Iterable[dict[str, Any]],
    participant_ids: Sequence[str] = PARTICIPANTS,
) -> str:
    tokens = {participant: 0 for participant in participant_ids}
    for turn in turns:
        name = str(turn.get("name", ""))
        if name in tokens and str(turn.get("role", "learner")) == "learner":
            tokens[name] += len(str(turn.get("text", "")).split())
    return min(participant_ids, key=lambda participant: tokens[participant])


def apply_rar_equity_v2(
    transcript: list[dict[str, Any]],
    rng: random.Random,
    *,
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[float, float, bool, str | None]:
    """Apply a deterministic invitation-to-lowest-contributor mechanism."""
    h_before = _stable_entropy(transcript)
    moderated = list(transcript)
    intervened = False
    target: str | None = None
    if h_before < threshold:
        target = lowest_contributor(transcript)
        moderated.append(
            {
                "name": "RAR_TUTOR",
                "role": "tutor",
                "text": EQUITY_INTERVENTION.format(name=target),
                "ts": 100.0,
            }
        )
        moderated.append(
            {
                "name": target,
                "role": "learner",
                "text": rng.choice(INVITED_RESPONSE),
                "ts": 101.0,
            }
        )
        intervened = True
    h_after = _stable_entropy(moderated)
    return h_before, h_after, intervened, target


def run_equity_stress_v2(
    *,
    n_groups: int = 50,
    seed: int = 2025,
    group_seed_base: int = 1000,
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Run the deterministic synthetic stress-test and return summary data."""
    if n_groups < 1:
        raise ValueError("n_groups must be >= 1")
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be in [0, 1]")
    rng = random.Random(seed)
    before: list[float] = []
    after: list[float] = []
    per_group: list[dict[str, Any]] = []
    n_intervened = 0
    for group_index in range(n_groups):
        transcript = generate_group(group_seed_base + group_index)
        h_before, h_after, intervened, target = apply_rar_equity_v2(
            transcript, rng, threshold=threshold
        )
        before.append(h_before)
        after.append(h_after)
        n_intervened += int(intervened)
        per_group.append(
            {
                "group": group_index + 1,
                "h_before": round(h_before, 4),
                "h_after": round(h_after, 4),
                "intervened": intervened,
                "invited_participant": target,
            }
        )
    deltas = [after_value - before_value for before_value, after_value in zip(before, after)]
    n_improved = sum(1 for delta in deltas if delta > 1e-9)
    return {
        "schema_version": "2.0.0",
        "stress_test_version": STRESS_TEST_VERSION,
        "metric": TOKEN_EQUITY_METRIC_VERSION,
        "threshold": threshold,
        "n_groups": n_groups,
        "seed": seed,
        "group_seed_base": group_seed_base,
        "n_intervened": n_intervened,
        "h_before_mean": round(statistics.mean(before), 4),
        "h_before_sd": round(statistics.pstdev(before), 4),
        "h_after_mean": round(statistics.mean(after), 4),
        "h_after_sd": round(statistics.pstdev(after), 4),
        "mean_delta": round(statistics.mean(deltas), 4),
        "n_improved": n_improved,
        "per_group": per_group,
        "simulation_note": (
            "Synthetic mechanism stress-test only; the invited learner's reply is "
            "stipulated, not observed human behavior."
        ),
    }
