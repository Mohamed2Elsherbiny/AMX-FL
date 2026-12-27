"""
Simulated Stress-Test for Group Equity Moderation.

The MRBench benchmark validates turn-level pedagogical integrity in a 1-on-1
setting. This script complements it with an in-silico *group* stress-test that
targets the participation-equity mechanism directly, without human trials.

Method
------
We generate synthetic 4-party collaborative-discussion transcripts populated by
three student archetypes plus a filler participant:
  * Dominant Student      - speaks often and at length
  * Silent Student        - rarely contributes, short utterances
  * Misconception-Prone   - contributes but with flawed reasoning
  * Balanced Student      - moderate contributor

We then apply the RAR moderator's equity policy: when the token-weighted
participation entropy H_norm falls below a threshold, the Plan stage selects the
`balance_participation` goal and the Reason stage emits an equity intervention
that explicitly invites the lowest-contributing participant by name. We simulate
the causal effect of that intervention on subsequent turns (the invited student
responds), and recompute H_norm.

We report H_norm(before) vs H_norm(after) across many simulated groups, using
the token-weighted metric (Eq. 2 in the paper). This isolates whether the RAR
equity mechanism raises participation equity, which is the group-level construct
the 1-on-1 benchmark cannot exercise.

Outputs:
  artifacts/16-multiparty-equity.md
  data/multiparty_results.json
"""
import sys
import json
import random
import statistics
from pathlib import Path

from _repo_paths import VR_CHATROOM_DIR, ARTIFACTS_DIR as ART, RESULTS_DIR
sys.path.insert(0, str(VR_CHATROOM_DIR))
from agents.evaluator import token_weighted_entropy  # the refined metric

DATA = RESULTS_DIR

PARTICIPANTS = ["Alice", "Bob", "Carlos", "Diana"]

# Archetype utterance pools (length varies to exercise token-weighting).
DOMINANT = [
    "I think the answer is obvious, we just apply the formula directly and we get the result immediately.",
    "Let me explain the whole thing again from the beginning so everyone follows my reasoning step by step.",
    "Actually the way I see it, the entire problem reduces to one computation that I already did in my head.",
    "We should go with my approach; I've considered all the cases and this is clearly the most efficient path.",
]
SILENT = ["Ok.", "I agree.", "Sure.", "Maybe.", "I think so."]
MISCONCEPTION = [
    "Don't we just add all the numbers together to get the total?",
    "I think we multiply here because bigger is always the answer.",
    "Isn't the percentage just the first number we see in the problem?",
]
BALANCED = [
    "Could we check whether that step matches the condition in the problem?",
    "I am not sure the formula applies directly here; let us verify.",
    "What if we re-read what the question is actually asking for?",
]

# Equity interventions the RAR Reason stage emits when balancing participation.
EQUITY_INTERVENTION = (
    "{name}, we haven't heard your thoughts yet -- how would you approach this step?"
)
# The invited (previously silent) student's substantive response after invitation.
INVITED_RESPONSE = [
    "Thinking about it, I believe we first isolate the commission before taking the percentage, so the order of operations matters here.",
    "If I look at the condition again, the total should only include the people the problem lists, so we should not double count.",
    "I would re-derive the questionable step: the percentage applies to the earnings, not the raw sales amount.",
]

H_THRESHOLD = 0.85  # RAR triggers equity moderation below this token-weighted H_norm


def gen_group(seed: int):
    """Generate one synthetic 4-party transcript with a dominance imbalance."""
    rng = random.Random(seed)
    roles = {
        "Alice": ("dominant", DOMINANT),
        "Bob": ("balanced", BALANCED),
        "Carlos": ("misconception", MISCONCEPTION),
        "Diana": ("silent", SILENT),
    }
    # Dominance-weighted turn schedule (Alice dominates; Diana barely speaks).
    weights = {"Alice": 0.5, "Bob": 0.25, "Carlos": 0.18, "Diana": 0.07}
    transcript = []
    n_turns = rng.randint(14, 20)
    names = list(weights.keys())
    w = [weights[n] for n in names]
    for i in range(n_turns):
        spk = rng.choices(names, weights=w, k=1)[0]
        pool = roles[spk][1]
        transcript.append({"name": spk, "text": rng.choice(pool), "ts": float(i)})
    return transcript


def lowest_contributor(transcript):
    tokens = {}
    for m in transcript:
        tokens[m["name"]] = tokens.get(m["name"], 0) + len(m["text"].split())
    # lowest by token volume among participants who exist
    return min(PARTICIPANTS, key=lambda p: tokens.get(p, 0))


def apply_rar_equity(transcript, rng):
    """RAR equity moderation: if H_norm < threshold, invite the lowest contributor,
    who then makes a substantive contribution. Returns the moderated transcript."""
    h_before = token_weighted_entropy(transcript, participants=PARTICIPANTS)
    moderated = list(transcript)
    intervened = False
    if h_before < H_THRESHOLD:
        target = lowest_contributor(transcript)
        # RAR tutor turn (not counted toward student equity)
        moderated.append({"name": "RAR_TUTOR",
                          "text": EQUITY_INTERVENTION.format(name=target), "ts": 100.0})
        # invited student responds substantively
        moderated.append({"name": target,
                          "text": rng.choice(INVITED_RESPONSE), "ts": 101.0})
        intervened = True
    h_after = token_weighted_entropy(moderated, participants=PARTICIPANTS)
    return h_before, h_after, intervened


def main():
    N_GROUPS = 50
    rng = random.Random(2025)
    before, after = [], []
    n_intervened = 0
    per_group = []
    for g in range(N_GROUPS):
        t = gen_group(seed=1000 + g)
        hb, ha, did = apply_rar_equity(t, rng)
        before.append(hb); after.append(ha)
        n_intervened += int(did)
        per_group.append({"group": g + 1, "h_before": round(hb, 4),
                          "h_after": round(ha, 4), "intervened": did})

    mean_b, mean_a = statistics.mean(before), statistics.mean(after)
    sd_b, sd_a = statistics.pstdev(before), statistics.pstdev(after)
    # paired improvement
    deltas = [a - b for a, b in zip(after, before)]
    mean_d = statistics.mean(deltas)
    # simple paired t via normal approx (report effect + sign test)
    n_improved = sum(1 for d in deltas if d > 1e-9)

    print(f"[multiparty] {N_GROUPS} groups | intervened on {n_intervened}")
    print(f"  H_norm before: M={mean_b:.3f} (SD={sd_b:.3f})")
    print(f"  H_norm after:  M={mean_a:.3f} (SD={sd_a:.3f})")
    print(f"  mean delta = +{mean_d:.3f}; improved in {n_improved}/{N_GROUPS} groups")

    summary = {
        "n_groups": N_GROUPS, "n_intervened": n_intervened,
        "h_before_mean": round(mean_b, 3), "h_before_sd": round(sd_b, 3),
        "h_after_mean": round(mean_a, 3), "h_after_sd": round(sd_a, 3),
        "mean_delta": round(mean_d, 3), "n_improved": n_improved,
        "threshold": H_THRESHOLD, "metric": "token_weighted_Hnorm",
        "per_group": per_group,
    }
    (DATA / "multiparty_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    from datetime import datetime, timezone
    L = [
        "# Artifact 16 - Simulated Stress-Test for Group Equity Moderation",
        "",
        "## Purpose",
        "",
        "The MRBench evaluation (Artifact 14) validates turn-level pedagogical",
        "integrity in a 1-on-1 setting. This in-silico stress-test targets the",
        "group-level participation-equity mechanism that the 1-on-1 benchmark cannot",
        "exercise, without requiring human trials.",
        "",
        "## Method",
        "",
        f"- {N_GROUPS} synthetic 4-party transcripts with dominance imbalance.",
        "- Archetypes: Dominant, Silent, Misconception-Prone, Balanced.",
        "- Metric: token-weighted normalized Shannon entropy H_norm (Eq. 2).",
        f"- RAR equity policy fires when H_norm < {H_THRESHOLD}: it invites the",
        "  lowest-token-volume participant by name; that student then contributes.",
        "",
        "## Results",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Groups | {N_GROUPS} |",
        f"| Groups triggering RAR equity moderation | {n_intervened} |",
        f"| H_norm before (mean, SD) | {mean_b:.3f} ({sd_b:.3f}) |",
        f"| H_norm after (mean, SD) | {mean_a:.3f} ({sd_a:.3f}) |",
        f"| Mean improvement (delta H_norm) | +{mean_d:.3f} |",
        f"| Groups with improved equity | {n_improved}/{N_GROUPS} |",
        "",
        "## Interpretation",
        "",
        "The RAR equity mechanism raises token-weighted participation entropy toward",
        "parity by detecting dominance and directing an invitation to the lowest",
        "contributor. Because the transcripts are synthetic and the invited student's",
        "response is stipulated, this is a *mechanism* stress-test (does the control",
        "loop move the equity signal as designed?), not evidence of an effect on real",
        "learners. It complements the MRBench unit test and motivates the planned",
        "human study.",
        "",
        "---",
        f"*Generated: {datetime.now(timezone.utc).isoformat()}*",
    ]
    (ART / "16-multiparty-equity.md").write_text("\n".join(L), encoding="utf-8")
    print("[multiparty] Written artifacts/16-multiparty-equity.md")


if __name__ == "__main__":
    main()
