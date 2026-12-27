"""Targeted v3 re-judge supplement for missing baseline judge labels.

The frozen v1 benchmark snapshot contains two baseline response records whose
per-judge label dictionaries have empty cells (source indices 24 and 41).
This module rebuilds the exact legacy judge prompt from
``legacy/scripts/run_benchmark.py``, validates captured Groq API responses
against the MRBench label schema, and exposes helpers used by both the live
capture runner and the deterministic v3 evaluation pipeline.

No API key is ever written into the capture, the repository, or logs. The live
runner reads the key from an environment variable or a caller-supplied file and
does not include it in the output.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from amxfl.evaluation.benchmark_v2 import DIMENSIONS, JUDGES

REJUDGE_VERSION = "3.0.0"
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
USER_AGENT = "amxfl-rejudge/3.0"

# Same system prompt as legacy/scripts/run_benchmark.py (kept verbatim).
JUDGE_SYSTEM = (
    "You are a strict educational-dialogue evaluator applying the MRBench pedagogical "
    "taxonomy for the student mistake-remediation task. Given a math problem, the "
    "dialogue history ending on a student's mistake, and a candidate tutor response, "
    "label the response on eight dimensions. Use EXACTLY these labels:\n"
    "- mistake_identification: yes | to_some_extent | no\n"
    "- mistake_location: yes | to_some_extent | no\n"
    "- revealing_of_the_answer: yes | no   (yes = it reveals the final answer)\n"
    "- providing_guidance: yes | to_some_extent | no\n"
    "- actionability: yes | to_some_extent | no\n"
    "- coherence: yes | to_some_extent | no\n"
    "- tutor_tone: encouraging | neutral | offensive\n"
    "- human_likeness: yes | to_some_extent | no\n"
    "Treat each dimension independently. Respond with ONLY a JSON object whose keys "
    "are the eight dimension names and values are the chosen labels."
)

ALLOWED_LABELS: dict[str, frozenset[str]] = {
    "mistake_identification": frozenset({"yes", "to_some_extent", "no"}),
    "mistake_location": frozenset({"yes", "to_some_extent", "no"}),
    "revealing_of_the_answer": frozenset({"yes", "no"}),
    "providing_guidance": frozenset({"yes", "to_some_extent", "no"}),
    "actionability": frozenset({"yes", "to_some_extent", "no"}),
    "coherence": frozenset({"yes", "to_some_extent", "no"}),
    "tutor_tone": frozenset({"encouraging", "neutral", "offensive"}),
    "human_likeness": frozenset({"yes", "to_some_extent", "no"}),
}

# Re-judge decoding parameters. The legacy script used max_tokens=1200 with
# temperature=0.0; current gpt-oss reasoning models can spend the whole 1200
# token budget on hidden reasoning and return truncated non-JSON. The prompt,
# temperature, and endpoint remain identical; max_tokens is raised so the JSON
# answer can complete, and a fixed seed is recorded for reproducibility.
REJUDGE_PARAMETERS: dict[str, Any] = {
    "temperature": 0.0,
    "max_tokens": 4096,
    "seed": 0,
}
CAPTURE_DATE = "2026-12-17"


class RejudgeValidationError(ValueError):
    """Raised when a capture or model response fails schema/provenance checks."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_json(value: Any) -> str:
    return _sha256_text(_canonical_json(value))


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _is_missing_label(value: Any) -> bool:
    if value is None:
        return True
    return str(value).strip() == ""


def format_history(inst: Mapping[str, Any]) -> str:
    return "\n".join(
        f"{turn['speaker']}: {turn['text']}" for turn in inst["history"]
    )


def build_judge_messages(
    inst: Mapping[str, Any], response_text: str
) -> list[dict[str, str]]:
    user = (
        f"Math problem:\n{inst['problem']}\n\n"
        f"Reference solution:\n{inst['reference_solution']}\n\n"
        f"Dialogue history (ends on student's mistake):\n{format_history(inst)}\n\n"
        f"Candidate tutor response to evaluate:\n{response_text}\n\n"
        "Return the JSON labels now."
    )
    return [
        {"role": "system", "content": JUDGE_SYSTEM},
        {"role": "user", "content": user},
    ]


def _extract_json_object(text: str) -> Any:
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


def parse_and_validate_labels(raw_content: str) -> dict[str, str]:
    """Parse a judge reply and fail closed unless all 8 labels are valid."""
    obj = _extract_json_object(raw_content)
    if not isinstance(obj, dict):
        raise RejudgeValidationError("judge response is not a JSON object")
    extra = sorted(set(obj) - set(DIMENSIONS))
    missing = [dim for dim in DIMENSIONS if dim not in obj]
    if extra or missing:
        raise RejudgeValidationError(
            f"judge response keys mismatch: missing={missing} extra={extra}"
        )
    labels: dict[str, str] = {}
    for dimension in DIMENSIONS:
        raw_value = obj.get(dimension)
        if not isinstance(raw_value, str):
            raise RejudgeValidationError(
                f"judge label for {dimension!r} is not a string"
            )
        value = raw_value.strip().lower().replace(" ", "_")
        if value not in ALLOWED_LABELS[dimension]:
            raise RejudgeValidationError(
                f"invalid label for {dimension!r}: {raw_value!r}"
            )
        labels[dimension] = value
    return labels


def _find_sample_item(
    sample_items: Sequence[Mapping[str, Any]],
    qid: str,
    source_record_index: int,
) -> tuple[int, Mapping[str, Any]]:
    matches = [
        (index, item)
        for index, item in enumerate(sample_items)
        if str(item.get("qid")) == str(qid)
    ]
    if len(matches) != 1:
        raise RejudgeValidationError(
            f"record {source_record_index} qid {qid!r} matched {len(matches)} "
            "sample rows; expected exactly one"
        )
    return matches[0]


def _missing_groups(
    v1_root: Path,
) -> list[dict[str, Any]]:
    sample_items = _load_json(v1_root / "datasets" / "mrbench_sample.json")
    records = _load_json(v1_root / "responses" / "benchmark_responses.json")
    if not isinstance(sample_items, list) or not isinstance(records, list):
        raise RejudgeValidationError("v1 sample/responses must be JSON lists")
    groups: list[dict[str, Any]] = []
    for record_index, record in enumerate(records):
        qid = str(record["qid"])
        for side_name in ("baseline", "rar"):
            side = record.get(side_name)
            if not isinstance(side, Mapping):
                raise RejudgeValidationError(
                    f"record {record_index} missing side {side_name}"
                )
            response_text = side.get("response")
            if not isinstance(response_text, str) or not response_text:
                raise RejudgeValidationError(
                    f"record {record_index} {side_name} has no response text"
                )
            by_judge = side.get("labels_by_judge") or {}
            if not isinstance(by_judge, Mapping):
                raise RejudgeValidationError(
                    f"record {record_index} {side_name} labels_by_judge is not a mapping"
                )
            for judge in JUDGES:
                raw_labels = by_judge.get(judge) or {}
                if not isinstance(raw_labels, Mapping):
                    raise RejudgeValidationError(
                        f"record {record_index} {side_name} {judge} labels are invalid"
                    )
                missing = [
                    dimension
                    for dimension in DIMENSIONS
                    if _is_missing_label(raw_labels.get(dimension))
                ]
                if not missing:
                    continue
                if len(missing) != len(DIMENSIONS):
                    raise RejudgeValidationError(
                        f"record {record_index} {side_name} {judge} has partial "
                        "missing labels; only fully missing judge groups are supported"
                    )
                sample_index, inst = _find_sample_item(
                    sample_items, qid, record_index
                )
                messages = build_judge_messages(inst, response_text)
                request_payload = {
                    "model": judge,
                    "messages": messages,
                    **REJUDGE_PARAMETERS,
                }
                groups.append(
                    {
                        "call_id": (
                            f"rejudge-r{record_index:03d}-{side_name}-"
                            f"{judge.replace('/', '_')}"
                        ),
                        "source_record_index": record_index,
                        "sample_row_index": sample_index,
                        "qid": qid,
                        "side": side_name,
                        "judge_model": judge,
                        "response_sha256": _sha256_text(response_text),
                        "request_sha256": _sha256_json(request_payload),
                        "messages": messages,
                    }
                )
    return groups


def build_rejudge_requests(v1_root: Path | str) -> list[dict[str, Any]]:
    """Deterministically enumerate the missing judge groups to re-judge."""
    return _missing_groups(Path(v1_root))


def _post_json(
    url: str,
    payload: Mapping[str, Any],
    api_key: str,
    *,
    timeout: int = 180,
    retries: int = 6,
) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    last_error: Exception | None = None
    for attempt in range(retries):
        request = urllib.request.Request(url, data=body, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 429 or exc.code >= 500:
                retry_after = exc.headers.get("retry-after")
                wait = float(retry_after) if retry_after else float(2**attempt + 2)
                time.sleep(min(wait, 60.0))
                continue
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RejudgeValidationError(
                f"Groq HTTP {exc.code}: {detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(min(2.0 * (attempt + 1), 30.0))
    raise RejudgeValidationError(f"Groq call failed after {retries} attempts: {last_error}")


def _read_api_key(api_key_file: Path | None) -> str:
    if api_key_file is not None:
        key = api_key_file.read_text(encoding="utf-8").strip()
    else:
        key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RejudgeValidationError(
            "no Groq API key available; set GROQ_API_KEY or pass --key-file"
        )
    return key


def _capture_call(
    group: Mapping[str, Any], api_key: str
) -> dict[str, Any]:
    payload = {
        "model": group["judge_model"],
        "messages": group["messages"],
        **REJUDGE_PARAMETERS,
    }
    response = _post_json(GROQ_API_URL, payload, api_key)
    choices = response.get("choices") or []
    if not choices:
        raise RejudgeValidationError(
            f"{group['call_id']}: API response has no choices"
        )
    choice = choices[0]
    message = choice.get("message") or {}
    raw_content = message.get("content")
    finish_reason = choice.get("finish_reason")
    if finish_reason != "stop":
        raise RejudgeValidationError(
            f"{group['call_id']}: finish_reason={finish_reason!r} (expected 'stop')"
        )
    if not isinstance(raw_content, str) or not raw_content.strip():
        raise RejudgeValidationError(
            f"{group['call_id']}: empty response content"
        )
    parsed_labels = parse_and_validate_labels(raw_content)
    usage = response.get("usage") or {}
    reasoning_tokens = (usage.get("completion_tokens_details") or {}).get(
        "reasoning_tokens"
    )
    return {
        **dict(group),
        "response": {
            "content": raw_content,
            "finish_reason": finish_reason,
            "response_id": response.get("id"),
            "response_model": response.get("model"),
            "created": response.get("created"),
            "system_fingerprint": response.get("system_fingerprint"),
            "usage": usage,
            "reasoning_tokens": reasoning_tokens,
        },
        "parsed_labels": parsed_labels,
    }


def run_rejudge_capture(
    v1_root: Path | str,
    output_path: Path | str,
    *,
    api_key_file: Path | str | None = None,
    capture_date: str = CAPTURE_DATE,
) -> dict[str, Any]:
    """Call Groq for every missing judge group and store a validated capture."""
    api_key = _read_api_key(Path(api_key_file) if api_key_file is not None else None)
    groups = build_rejudge_requests(v1_root)
    if not groups:
        raise RejudgeValidationError("no missing judge groups to re-judge")
    calls: list[dict[str, Any]] = []
    for group in groups:
        call = _capture_call(group, api_key)
        calls.append(call)
        labels = call["parsed_labels"]
        print(
            f"[rejudge-v3] {call['call_id']} model={call['judge_model']} "
            f"labels={json.dumps(labels, sort_keys=True)}"
        )
        time.sleep(1.0)
    capture = {
        "schema_version": REJUDGE_VERSION,
        "rejudge_version": REJUDGE_VERSION,
        "capture_date": capture_date,
        "api_endpoint": GROQ_API_URL,
        "judge_prompt_version": "legacy_run_benchmark_judge_system_v1",
        "judge_prompt_sha256": _sha256_text(JUDGE_SYSTEM),
        "parameters": dict(REJUDGE_PARAMETERS),
        "source_snapshot": "benchmarks/v1",
        "calls": calls,
        "notes": [
            "Only originally missing judge label groups were requested.",
            "No API key, bearer token, or authorization header is stored.",
            "Raw model response content and parsed labels are both retained.",
            "Derived v3 statistics are deterministic given this captured file.",
        ],
    }
    _validate_capture_structure(capture, Path(v1_root))
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(capture, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return capture


def _validate_no_secret_material(capture: Mapping[str, Any]) -> None:
    text = json.dumps(capture, ensure_ascii=False)
    checks = (
        (r"gsk_[A-Za-z0-9]{16,}", "Groq API key"),
        (r"(?i)\bbearer\s+[A-Za-z0-9._-]{8,}", "bearer token"),
        (r'(?i)"authorization"\s*:', "authorization header field"),
    )
    for pattern, label in checks:
        if re.search(pattern, text):
            raise RejudgeValidationError(
                f"capture contains forbidden secret-like material: {label}"
            )


def _validate_capture_structure(
    capture: Mapping[str, Any], v1_root: Path
) -> list[dict[str, Any]]:
    _validate_no_secret_material(capture)
    if capture.get("schema_version") != REJUDGE_VERSION:
        raise RejudgeValidationError("unexpected rejudge capture schema_version")
    if capture.get("api_endpoint") != GROQ_API_URL:
        raise RejudgeValidationError("unexpected rejudge API endpoint")
    if capture.get("parameters") != REJUDGE_PARAMETERS:
        raise RejudgeValidationError("unexpected rejudge parameters")
    calls = capture.get("calls")
    if not isinstance(calls, list) or not calls:
        raise RejudgeValidationError("rejudge capture has no calls")

    expected_groups = build_rejudge_requests(v1_root)
    expected_by_key = {
        (
            int(group["source_record_index"]),
            group["side"],
            group["judge_model"],
        ): group
        for group in expected_groups
    }
    seen: set[tuple[int, str, str]] = set()
    validated: list[dict[str, Any]] = []
    for call in calls:
        if not isinstance(call, Mapping):
            raise RejudgeValidationError("rejudge call entry is not an object")
        key = (
            int(call.get("source_record_index", -1)),
            str(call.get("side", "")),
            str(call.get("judge_model", "")),
        )
        if key in seen:
            raise RejudgeValidationError(f"duplicate rejudge call for {key}")
        if key not in expected_by_key:
            raise RejudgeValidationError(
                f"rejudge call {key} does not match any missing v1 judge group"
            )
        seen.add(key)
        expected = expected_by_key[key]
        for field in (
            "call_id",
            "qid",
            "sample_row_index",
            "response_sha256",
            "request_sha256",
            "messages",
        ):
            if call.get(field) != expected[field]:
                raise RejudgeValidationError(
                    f"rejudge call {key} field {field!r} does not match v1/prompt"
                )
        response = call.get("response")
        if not isinstance(response, Mapping):
            raise RejudgeValidationError(f"rejudge call {key} has no response block")
        if response.get("finish_reason") != "stop":
            raise RejudgeValidationError(
                f"rejudge call {key} did not finish cleanly"
            )
        raw_content = response.get("content")
        if not isinstance(raw_content, str):
            raise RejudgeValidationError(f"rejudge call {key} content is not text")
        parsed = parse_and_validate_labels(raw_content)
        if call.get("parsed_labels") != parsed:
            raise RejudgeValidationError(
                f"rejudge call {key} parsed_labels does not match raw content"
            )
        validated.append(dict(call))
    if seen != set(expected_by_key):
        missing = sorted(set(expected_by_key) - seen)
        raise RejudgeValidationError(f"rejudge capture missing groups: {missing}")
    return validated


def validate_rejudge_capture(
    capture: Mapping[str, Any], v1_root: Path | str
) -> list[dict[str, Any]]:
    """Public fail-closed validation returning the validated calls."""
    return _validate_capture_structure(capture, Path(v1_root))




def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "Capture Groq re-judge responses for missing v1 judge label groups. "
            "Requires GROQ_API_KEY or --key-file; never stores the key."
        )
    )
    parser.add_argument(
        "--v1",
        type=Path,
        default=Path("benchmarks/v1"),
        help="Frozen v1 snapshot root (default: benchmarks/v1)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("benchmarks/v3/rejudge/raw_judge_responses_v3.json"),
        help="Capture output path",
    )
    parser.add_argument(
        "--key-file",
        type=Path,
        default=None,
        help="Path to a file containing the Groq API key (mode 600 recommended)",
    )
    args = parser.parse_args(argv)
    capture = run_rejudge_capture(
        args.v1,
        args.output,
        api_key_file=args.key_file,
    )
    print(
        f"[rejudge-v3] wrote {args.output} with {len(capture['calls'])} calls"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ALLOWED_LABELS",
    "CAPTURE_DATE",
    "GROQ_API_URL",
    "GROQ_MODELS_URL",
    "JUDGE_SYSTEM",
    "REJUDGE_PARAMETERS",
    "REJUDGE_VERSION",
    "RejudgeValidationError",
    "build_judge_messages",
    "build_rejudge_requests",
    "format_history",
    "parse_and_validate_labels",
    "run_rejudge_capture",
    "validate_rejudge_capture",
]
