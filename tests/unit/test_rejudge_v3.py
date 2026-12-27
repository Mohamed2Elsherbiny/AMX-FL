from __future__ import annotations

import ast
import copy
import json
import re
from pathlib import Path

import pytest

from amxfl.evaluation.rejudge_v3 import (
    ALLOWED_LABELS,
    GROQ_API_URL,
    JUDGE_SYSTEM,
    REJUDGE_PARAMETERS,
    RejudgeValidationError,
    build_judge_messages,
    build_rejudge_requests,
    parse_and_validate_labels,
    validate_rejudge_capture,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
V1_ROOT = REPO_ROOT / "benchmarks" / "v1"
CAPTURE_PATH = (
    REPO_ROOT / "benchmarks" / "v3" / "rejudge" / "raw_judge_responses_v3.json"
)


def _load_capture() -> dict:
    return json.loads(CAPTURE_PATH.read_text(encoding="utf-8"))


def test_judge_system_matches_legacy_source_literal() -> None:
    legacy = (REPO_ROOT / "legacy" / "scripts" / "run_benchmark.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(legacy)
    legacy_prompt = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "JUDGE_SYSTEM"
            for target in node.targets
        ):
            legacy_prompt = ast.literal_eval(node.value)
            break
    assert legacy_prompt == JUDGE_SYSTEM


def test_judge_user_message_matches_legacy_template() -> None:
    inst = {
        "problem": "What is 2+2?",
        "reference_solution": "4",
        "history": [
            {"speaker": "student", "text": "2+2=5"},
            {"speaker": "tutor", "text": "Let's check."},
        ],
    }
    messages = build_judge_messages(inst, "Try again.")
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == JUDGE_SYSTEM
    assert messages[1]["content"] == (
        "Math problem:\nWhat is 2+2?\n\n"
        "Reference solution:\n4\n\n"
        "Dialogue history (ends on student's mistake):\n"
        "student: 2+2=5\ntutor: Let's check.\n\n"
        "Candidate tutor response to evaluate:\nTry again.\n\n"
        "Return the JSON labels now."
    )


def test_build_rejudge_requests_covers_exact_missing_groups() -> None:
    groups = build_rejudge_requests(V1_ROOT)
    keys = [
        (
            group["source_record_index"],
            group["qid"],
            group["side"],
            group["judge_model"],
        )
        for group in groups
    ]
    assert keys == [
        (24, "5000928", "baseline", "openai/gpt-oss-20b"),
        (41, "5000985", "baseline", "openai/gpt-oss-20b"),
        (41, "5000985", "baseline", "openai/gpt-oss-120b"),
    ]
    assert all(len(group["messages"]) == 2 for group in groups)
    assert all(len(group["request_sha256"]) == 64 for group in groups)
    assert all(len(group["response_sha256"]) == 64 for group in groups)
    assert len({group["call_id"] for group in groups}) == 3


def test_parse_and_validate_labels_is_strict() -> None:
    valid = {
        "mistake_identification": "YES",
        "mistake_location": "To Some Extent",
        "revealing_of_the_answer": "no",
        "providing_guidance": "yes",
        "actionability": "no",
        "coherence": "yes",
        "tutor_tone": "Encouraging",
        "human_likeness": "to_some_extent",
    }
    parsed = parse_and_validate_labels(json.dumps(valid))
    assert parsed["mistake_identification"] == "yes"
    assert parsed["mistake_location"] == "to_some_extent"
    assert parsed["tutor_tone"] == "encouraging"
    assert parsed["human_likeness"] == "to_some_extent"
    assert set(ALLOWED_LABELS) == set(valid)

    fenced = "Here you go:\n" + json.dumps(valid) + "\n"
    assert parse_and_validate_labels(fenced) == parsed

    with pytest.raises(RejudgeValidationError):
        parse_and_validate_labels("not json")
    with pytest.raises(RejudgeValidationError):
        parse_and_validate_labels(json.dumps({**valid, "extra": "yes"}))
    missing = dict(valid)
    missing.pop("coherence")
    with pytest.raises(RejudgeValidationError):
        parse_and_validate_labels(json.dumps(missing))
    with pytest.raises(RejudgeValidationError):
        parse_and_validate_labels(
            json.dumps({**valid, "revealing_of_the_answer": "to_some_extent"})
        )
    with pytest.raises(RejudgeValidationError):
        parse_and_validate_labels(json.dumps({**valid, "tutor_tone": "happy"}))


def test_checked_in_capture_validates_and_has_no_secret_material() -> None:
    capture = _load_capture()
    calls = validate_rejudge_capture(capture, V1_ROOT)
    assert len(calls) == 3
    assert capture["api_endpoint"] == GROQ_API_URL
    assert capture["parameters"] == REJUDGE_PARAMETERS
    assert capture["parameters"] == {
        "temperature": 0.0,
        "max_tokens": 4096,
        "seed": 0,
    }
    text = CAPTURE_PATH.read_text(encoding="utf-8")
    assert not re.search(r"gsk_[A-Za-z0-9]{16,}", text)
    assert not re.search(r"(?i)\bbearer\s+[A-Za-z0-9._-]{8,}", text)
    assert "api_key" not in text.lower()
    assert "/tmp/opencode" not in text


def test_capture_validation_fails_closed_on_tampering() -> None:
    capture = _load_capture()

    mismatched = copy.deepcopy(capture)
    mismatched["calls"][0]["parsed_labels"]["coherence"] = "no"
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(mismatched, V1_ROOT)

    missing_call = copy.deepcopy(capture)
    missing_call["calls"].pop()
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(missing_call, V1_ROOT)

    wrong_response = copy.deepcopy(capture)
    wrong_response["calls"][0]["response_sha256"] = "0" * 64
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(wrong_response, V1_ROOT)

    wrong_index = copy.deepcopy(capture)
    wrong_index["calls"][0]["source_record_index"] = 0
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(wrong_index, V1_ROOT)

    secret = copy.deepcopy(capture)
    secret["notes"].append("gsk_" + "A" * 32)
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(secret, V1_ROOT)

    wrong_params = copy.deepcopy(capture)
    wrong_params["parameters"]["max_tokens"] = 1200
    with pytest.raises(RejudgeValidationError):
        validate_rejudge_capture(wrong_params, V1_ROOT)
