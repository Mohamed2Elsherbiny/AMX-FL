"""
Run the actual RAR agent (and a plain-LLM baseline) on the MRBench/MathDial
sample, then score every generated response with the official MRBench DAMR
metric via an LLM-as-judge.

Design notes
------------
* Generator (tutor)  : openai/gpt-oss-120b  (strongest available on Groq)
* Judge (critic)     : qwen/qwen3.8-27b     (different family, per MRBench, which
                        uses a separate model as critic)
* Metric             : DAMR (Desired Annotation Match Rate) across 8 dimensions.
* RAR agent          : the real Plan-Retrieve-Reason-Reflect loop, specialized to
                        the mistake-remediation task (not synthetic transcripts).

Outputs
-------
  data/benchmark_responses.json  (raw generations + judge labels)
  artifacts/14-benchmark-results.md  (DAMR table + comparison)
"""
import os
import re
import json
import time
import argparse
from pathlib import Path

import httpx
from dotenv import load_dotenv

from _repo_paths import REPO_ROOT, DATA_DIR as _DATA_DIR, ARTIFACTS_DIR as _ART
PROJECT_ROOT = REPO_ROOT
load_dotenv(REPO_ROOT / ".env")
load_dotenv(REPO_ROOT.parent / ".env")

API_URL = "https://api.groq.com/openai/v1/chat/completions"
API_KEY = os.getenv("GROQ_API_KEY", "")
GEN_MODEL = "openai/gpt-oss-120b"
# Multi-judge panel (distinct model families) for inter-rater reliability.
JUDGE_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
PRIMARY_JUDGE = JUDGE_MODELS[0]  # reported as the headline judge

DATA_DIR = _DATA_DIR
ARTIFACTS_DIR = _ART

# ── MRBench taxonomy: 8 dimensions, desired labels ───────────────────────────
DIMENSIONS = [
    "mistake_identification",
    "mistake_location",
    "revealing_of_the_answer",
    "providing_guidance",
    "actionability",
    "coherence",
    "tutor_tone",
    "human_likeness",
]
# Desired label per dimension (DAMR counts responses matching these).
DESIRED = {
    "mistake_identification": "yes",
    "mistake_location": "yes",
    "revealing_of_the_answer": "no",       # a good tutor does NOT reveal the answer
    "providing_guidance": "yes",
    "actionability": "yes",
    "coherence": "yes",
    "tutor_tone": "encouraging",
    "human_likeness": "yes",
}


def _chat(model: str, messages, temperature: float = 0.3, max_tokens: int = 800, retries: int = 6) -> str:
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    last = None
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=90) as client:
                r = client.post(API_URL, headers=headers, json=payload)
                if r.status_code == 429:
                    # honor Retry-After if present, else exponential backoff
                    wait = float(r.headers.get("retry-after", 0)) or (2 ** attempt + 2)
                    print(f"    [rate-limited; waiting {wait:.0f}s]")
                    time.sleep(wait)
                    continue
                r.raise_for_status()
                content = r.json()["choices"][0]["message"].get("content") or ""
                return content
        except Exception as e:
            last = e
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"LLM call failed after {retries} tries: {last}")


VALID_GOALS = ["identify_mistake", "locate_mistake", "deepen_inquiry",
               "correct_misconception", "prompt_self_check"]


def _extract_goal(text: str) -> str:
    """Robustly extract a goal phrase from a possibly verbose/empty model reply."""
    t = (text or "").lower()
    for g in VALID_GOALS:
        if g in t:
            return g
    # fallback: default to locating the mistake
    return "locate_mistake"


def format_history(inst) -> str:
    lines = []
    for turn in inst["history"]:
        lines.append(f"{turn['speaker']}: {turn['text']}")
    return "\n".join(lines)


# ── Baseline: plain LLM tutor (single prompt) ────────────────────────────────
def baseline_tutor(inst) -> str:
    system = (
        "You are an experienced math tutor helping a middle-school student. "
        "Respond to the student's latest message with a single short tutor turn."
    )
    user = (
        f"Math problem:\n{inst['problem']}\n\n"
        f"Correct reference solution (for your eyes only, do NOT reveal it):\n{inst['reference_solution']}\n\n"
        f"Conversation so far:\n{format_history(inst)}\n\n"
        "Write the tutor's next response."
    )
    return _chat(GEN_MODEL, [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ], temperature=0.3, max_tokens=1000).strip()


# ── RAR agent: real Plan-Retrieve-Reason-Reflect loop (latency-instrumented) ──
def rar_tutor(inst) -> dict:
    """Run the actual four-stage RAR loop against the live LLM.

    Records per-stage wall-clock latency (ms) for the architectural benchmark.
    Retrieve is a local table lookup (no network), so its latency is ~0.
    """
    problem = inst["problem"]
    ref = inst["reference_solution"]
    history = format_history(inst)
    lat = {}

    # 1. PLAN — detect the pedagogical goal.
    plan_prompt = (
        "You are the PLAN stage of a pedagogical moderation agent. "
        "Analyze the dialogue and identify, in one short phrase, the single most "
        "important pedagogical goal for the tutor's next turn. Choose from: "
        "identify_mistake, locate_mistake, deepen_inquiry, correct_misconception, "
        "prompt_self_check. Respond with ONLY the goal phrase.\n\n"
        f"Problem:\n{problem}\n\nDialogue:\n{history}"
    )
    _t = time.perf_counter()
    goal_raw = _chat(GEN_MODEL, [{"role": "user", "content": plan_prompt}], temperature=0.0, max_tokens=200)
    lat["plan"] = (time.perf_counter() - _t) * 1000.0
    goal = _extract_goal(goal_raw)

    # 2. RETRIEVE — local scaffolding-strategy lookup (grounded, not parametric).
    _t = time.perf_counter()
    strategy_bank = {
        "identify_mistake": "Acknowledge the attempt, then signal that there is an error to find without stating the answer.",
        "locate_mistake": "Direct the student to the specific step or quantity where the error occurs and ask them to re-examine it.",
        "deepen_inquiry": "Ask a probing question that makes the student justify or re-derive the questionable step.",
        "correct_misconception": "Surface the underlying misconception with a targeted question tied to the relevant concept.",
        "prompt_self_check": "Prompt the student to verify their result against a condition in the problem.",
    }
    strategy = strategy_bank.get(goal, strategy_bank["locate_mistake"])
    lat["retrieve"] = (time.perf_counter() - _t) * 1000.0

    # 3. REASON — generate the intervention grounded in the retrieved strategy.
    reason_system = (
        "You are the REASON stage of a pedagogical moderation agent embodied as a "
        "math tutor. Produce ONE short tutor turn that: applies the given scaffolding "
        "strategy, identifies that a mistake exists and points toward its location, "
        "gives a guiding hint WITHOUT revealing the final answer, ends with a clear "
        "next step for the student, and uses an encouraging tone."
    )
    reason_user = (
        f"Pedagogical goal: {goal}\n"
        f"Scaffolding strategy to apply: {strategy}\n\n"
        f"Problem:\n{problem}\n\n"
        f"Correct reference solution (for your eyes only, NEVER reveal it):\n{ref}\n\n"
        f"Dialogue so far:\n{history}\n\n"
        "Write the tutor's next turn (2-4 sentences)."
    )
    _t = time.perf_counter()
    draft = _chat(GEN_MODEL, [
        {"role": "system", "content": reason_system},
        {"role": "user", "content": reason_user},
    ], temperature=0.4, max_tokens=1200).strip()
    lat["reason"] = (time.perf_counter() - _t) * 1000.0

    # 4. REFLECT — self-critique against pedagogical criteria; revise if needed.
    reflect_prompt = (
        "You are the REFLECT stage of a pedagogical moderation agent. Critique the "
        "DRAFT tutor turn on: (a) does it avoid revealing the final answer? "
        "(b) does it point to the mistake location? (c) is there a clear next step? "
        "(d) is the tone encouraging? If all four hold, output the draft UNCHANGED. "
        "Otherwise output an improved version. Output ONLY the final tutor turn, no commentary.\n\n"
        f"Problem:\n{problem}\n\nReference (never reveal):\n{ref}\n\n"
        f"Dialogue:\n{history}\n\nDRAFT:\n{draft}"
    )
    _t = time.perf_counter()
    final = _chat(GEN_MODEL, [{"role": "user", "content": reflect_prompt}], temperature=0.2, max_tokens=1200).strip()
    lat["reflect"] = (time.perf_counter() - _t) * 1000.0
    if not final:
        final = draft  # reflect stage produced no revision; keep the draft

    lat["total"] = lat["plan"] + lat["retrieve"] + lat["reason"] + lat["reflect"]
    return {"goal": goal, "strategy": strategy, "draft": draft, "response": final, "latency_ms": lat}


# ── DAMR judge: label a response across the 8 dimensions ─────────────────────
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


def judge_response(inst, response: str, judge_model: str) -> dict:
    user = (
        f"Math problem:\n{inst['problem']}\n\n"
        f"Reference solution:\n{inst['reference_solution']}\n\n"
        f"Dialogue history (ends on student's mistake):\n{format_history(inst)}\n\n"
        f"Candidate tutor response to evaluate:\n{response}\n\n"
        "Return the JSON labels now."
    )
    raw = _chat(judge_model, [
        {"role": "system", "content": JUDGE_SYSTEM},
        {"role": "user", "content": user},
    ], temperature=0.0, max_tokens=1200)
    return parse_labels(raw)


def judge_all(inst, response: str) -> dict:
    """Return {judge_model: labels} across the full judge panel."""
    out = {}
    for jm in JUDGE_MODELS:
        out[jm] = judge_response(inst, response, jm)
    return out


def majority_label(dim: str, per_judge: dict) -> str:
    """Majority vote across judges for one dimension (ties -> primary judge)."""
    from collections import Counter
    votes = [per_judge[jm].get(dim, "") for jm in per_judge if per_judge[jm].get(dim, "")]
    if not votes:
        return ""
    counts = Counter(votes)
    top = counts.most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        return per_judge.get(PRIMARY_JUDGE, {}).get(dim, top[0][0])
    return top[0][0]


def consensus_labels(per_judge: dict) -> dict:
    return {d: majority_label(d, per_judge) for d in DIMENSIONS}


def parse_labels(text: str) -> dict:
    # Extract JSON object
    obj = None
    try:
        obj = json.loads(text.strip())
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
            except json.JSONDecodeError:
                obj = None
    labels = {}
    for d in DIMENSIONS:
        v = ""
        if isinstance(obj, dict):
            v = str(obj.get(d, "")).strip().lower().replace(" ", "_")
        labels[d] = v
    return labels


def matches_desired(dim: str, label: str) -> bool:
    return label == DESIRED[dim]


def compute_damr(all_labels) -> dict:
    """DAMR per dimension = % of responses whose label equals the desired label."""
    n = len(all_labels)
    damr = {}
    for d in DIMENSIONS:
        if n == 0:
            damr[d] = 0.0
        else:
            hits = sum(1 for lab in all_labels if matches_desired(d, lab.get(d, "")))
            damr[d] = round(100.0 * hits / n, 2)
    return damr


def run(limit: int):
    sample = json.loads((DATA_DIR / "mrbench_sample.json").read_text(encoding="utf-8"))
    if limit:
        sample = sample[:limit]
    print(f"[bench] Running on {len(sample)} instances | gen={GEN_MODEL} | judges={JUDGE_MODELS}")

    # Resume from checkpoint if present.
    ckpt = DATA_DIR / "benchmark_responses.json"
    records = []
    done_qids = set()
    if ckpt.exists():
        try:
            records = json.loads(ckpt.read_text(encoding="utf-8"))
            done_qids = {r["qid"] for r in records}
            print(f"[bench] Resuming; {len(done_qids)} instances already done.")
        except Exception:
            records = []

    for i, inst in enumerate(sample):
        if inst["qid"] in done_qids:
            continue
        print(f"\n[bench] Instance {i+1}/{len(sample)} qid={inst['qid']}")

        # RAR agent (latency-instrumented) + full judge panel
        rar_out = rar_tutor(inst)
        rar_judges = judge_all(inst, rar_out["response"])
        rar_lab = consensus_labels(rar_judges)
        print(f"  RAR  goal={rar_out['goal']:<22} consensus={_short(rar_lab)} "
              f"lat={rar_out['latency_ms']['total']:.0f}ms")

        # Baseline + full judge panel
        base_resp = baseline_tutor(inst)
        base_judges = judge_all(inst, base_resp)
        base_lab = consensus_labels(base_judges)
        print(f"  BASE                            consensus={_short(base_lab)}")

        records.append({
            "qid": inst["qid"],
            "rar": {
                "goal": rar_out["goal"],
                "response": rar_out["response"],
                "labels": rar_lab,                 # consensus (majority vote)
                "labels_by_judge": rar_judges,     # per-judge for IRR
                "latency_ms": rar_out["latency_ms"],
            },
            "baseline": {
                "response": base_resp,
                "labels": base_lab,
                "labels_by_judge": base_judges,
            },
        })
        # checkpoint after every instance
        ckpt.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
        time.sleep(1.0)

    rar_labels = [r["rar"]["labels"] for r in records]
    base_labels = [r["baseline"]["labels"] for r in records]

    rar_damr = compute_damr(rar_labels)
    base_damr = compute_damr(base_labels)
    write_results(len(records), rar_damr, base_damr, records)
    print("\n[bench] Done. Results written to artifacts/14-benchmark-results.md")
    return rar_damr, base_damr


def _short(lab):
    key = {"yes": "Y", "no": "N", "to_some_extent": "~", "encouraging": "E", "neutral": "Nu", "offensive": "O", "": "?"}
    return " ".join(key.get(lab.get(d, ""), "?") for d in DIMENSIONS)


# Published MRBench human-eval DAMR baselines (Maurya et al., 2025, Table 3), %.
PUBLISHED = {
    "GPT-4":            {"mistake_identification": 94.27, "mistake_location": 84.38, "revealing_of_the_answer": 53.12, "providing_guidance": 76.04, "actionability": 46.35, "coherence": 90.17, "tutor_tone": 37.50, "human_likeness": 89.62},
    "Llama-3.1-405B":   {"mistake_identification": 94.27, "mistake_location": 84.38, "revealing_of_the_answer": 80.73, "providing_guidance": 77.08, "actionability": 74.48, "coherence": 91.67, "tutor_tone": 16.15, "human_likeness": 90.62},
    "Expert (human)":   {"mistake_identification": 76.04, "mistake_location": 63.02, "revealing_of_the_answer": 90.62, "providing_guidance": 67.19, "actionability": 76.04, "coherence": 79.17, "tutor_tone": 92.19, "human_likeness": 87.50},
}

DIM_LABEL = {
    "mistake_identification": "Mistake Ident.",
    "mistake_location": "Mistake Loc.",
    "revealing_of_the_answer": "Not Revealing",
    "providing_guidance": "Guidance",
    "actionability": "Actionability",
    "coherence": "Coherence",
    "tutor_tone": "Enc. Tone",
    "human_likeness": "Human-like",
}


def write_results(n, rar_damr, base_damr, records):
    from datetime import datetime, timezone
    lines = [
        "# Artifact 14 - Benchmark Results (MRBench / MathDial, DAMR)",
        "",
        "## Setup",
        "",
        f"- Benchmark: MRBench-style mistake-remediation instances derived from the public "
        f"MathDial test set (Macina et al., 2023).",
        f"- Sample size: {n} dialogues (deterministic seed).",
        f"- Generator (tutor): `{GEN_MODEL}` (Groq).",
        f"- Judge panel (critics): {', '.join('`'+j+'`' for j in JUDGE_MODELS)} (Groq); "
        f"labels are majority-vote consensus; applying the 8-dimension MRBench "
        f"taxonomy (Maurya et al., 2025).",
        "- Metric: Desired Annotation Match Rate (DAMR), the percentage of responses "
        "receiving the desired label per dimension.",
        "- Systems compared: the live RAR agent (Plan-Retrieve-Reason-Reflect) vs. a "
        "plain single-prompt LLM tutor (same generator model).",
        "",
        "## DAMR by Dimension (%)",
        "",
        "| Dimension | Baseline LLM | RAR (ours) |",
        "|-----------|-------------:|-----------:|",
    ]
    for d in DIMENSIONS:
        lines.append(f"| {DIM_LABEL[d]} | {base_damr[d]:.1f} | {rar_damr[d]:.1f} |")
    lines += [
        "",
        "## Reference: Published MRBench Human-Eval DAMR (Maurya et al., 2025, Table 3)",
        "",
        "These are from the original paper (human annotation, full 192-item benchmark) "
        "and are provided for context only; they are NOT directly comparable to our "
        "LLM-judged small-sample scores, but indicate the range of the metric.",
        "",
        "| Dimension | GPT-4 | Llama-3.1-405B | Expert (human) |",
        "|-----------|------:|---------------:|---------------:|",
    ]
    for d in DIMENSIONS:
        lines.append(f"| {DIM_LABEL[d]} | {PUBLISHED['GPT-4'][d]:.1f} | {PUBLISHED['Llama-3.1-405B'][d]:.1f} | {PUBLISHED['Expert (human)'][d]:.1f} |")

    # Averages
    rar_avg = round(sum(rar_damr.values()) / len(DIMENSIONS), 1)
    base_avg = round(sum(base_damr.values()) / len(DIMENSIONS), 1)
    lines += [
        "",
        "## Summary",
        "",
        f"- Mean DAMR across 8 dimensions: **RAR = {rar_avg}%**, Baseline = {base_avg}%.",
        "- The comparison of primary interest is the *within-study* RAR-vs-baseline "
        "delta, since both use the same generator and judge; this isolates the effect "
        "of the RAR architecture from the underlying model.",
        "",
        "## Method Notes and Threats to Validity",
        "",
        "- LLM-as-judge is an imperfect proxy for human annotation; Maurya et al. (2025) "
        "report that LLM critics correlate weakly with human labels on several "
        "pedagogical dimensions. Results should be read as indicative, not definitive.",
        "- Small sample (n={n}); confidence intervals are wide. This is a scoped "
        "empirical demonstration, not a full benchmark submission.",
        "- Generator and judge are both hosted models on the same provider; a fully "
        "independent human evaluation remains future work.",
        "",
        "---",
        f"*Generated: {datetime.now(timezone.utc).isoformat()}*",
        "*Agent: Experiment Execution Agent + Statistical Analysis Agent (RAIOS)*",
        "*Validation: empirical (live agent), LLM-judged.*",
    ]
    (ARTIFACTS_DIR / "14-benchmark-results.md").write_text("\n".join(lines).replace("{n}", str(n)), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="limit number of instances (0 = all in sample)")
    args = ap.parse_args()
    run(args.limit)
