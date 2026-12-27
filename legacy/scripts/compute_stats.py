"""
Statistical analysis of the MRBench/MathDial benchmark run (n=41).

Computes, per pedagogical dimension:
  * DAMR (%) for baseline and RAR under majority-vote consensus labels
  * Wilson score 95% confidence intervals for each DAMR
  * McNemar's exact test on the paired "meets-desired" binary outcomes
    (baseline vs RAR on the same items)

And, for inter-rater reliability across the 3 LLM judges:
  * Pairwise Cohen's kappa (per dimension, averaged)
  * Krippendorff's alpha (nominal) across all judges/items/dimensions

Outputs:
  artifacts/15-statistics.md
  data/stats_summary.json   (machine-readable, for the manuscript tables)
"""
import json
import itertools
from pathlib import Path
from collections import Counter

import numpy as np
from scipy.stats import binomtest, norm

from _repo_paths import DATA_DIR as DATA, ARTIFACTS_DIR as ART, RESULTS_DIR

DIMENSIONS = [
    "mistake_identification", "mistake_location", "revealing_of_the_answer",
    "providing_guidance", "actionability", "coherence", "tutor_tone", "human_likeness",
]
DESIRED = {
    "mistake_identification": "yes", "mistake_location": "yes",
    "revealing_of_the_answer": "no", "providing_guidance": "yes",
    "actionability": "yes", "coherence": "yes",
    "tutor_tone": "encouraging", "human_likeness": "yes",
}
DIM_LABEL = {
    "mistake_identification": "Mistake identification",
    "mistake_location": "Mistake location",
    "revealing_of_the_answer": "Not revealing answer",
    "providing_guidance": "Providing guidance",
    "actionability": "Actionability",
    "coherence": "Coherence",
    "tutor_tone": "Encouraging tone",
    "human_likeness": "Human-likeness",
}
JUDGES = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]


# ── Wilson score interval ────────────────────────────────────────────────────
def wilson_ci(k, n, conf=0.95):
    if n == 0:
        return (0.0, 0.0)
    z = norm.ppf(1 - (1 - conf) / 2)
    p = k / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    half = (z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    return (max(0.0, center - half) * 100, min(1.0, center + half) * 100)


# ── McNemar exact test (paired binary) ───────────────────────────────────────
def mcnemar_exact(b, c):
    """b = baseline-only successes, c = RAR-only successes (discordant pairs)."""
    n = b + c
    if n == 0:
        return 1.0
    # exact binomial two-sided test on discordant pairs
    return binomtest(min(b, c), n, 0.5, alternative="two-sided").pvalue


# ── Cohen's kappa (nominal, two raters) ──────────────────────────────────────
def cohen_kappa(labels_a, labels_b):
    cats = sorted(set(labels_a) | set(labels_b))
    if len(cats) < 2:
        return 1.0  # perfect (degenerate) agreement
    idx = {c: i for i, c in enumerate(cats)}
    n = len(labels_a)
    obs = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    # expected agreement
    ca = Counter(labels_a); cb = Counter(labels_b)
    exp = sum((ca[c] / n) * (cb[c] / n) for c in cats)
    if exp == 1.0:
        return 1.0
    return (obs - exp) / (1 - exp)


# ── Krippendorff's alpha (nominal) ───────────────────────────────────────────
def krippendorff_alpha_nominal(data):
    """data: list of items; each item is a list of rater labels (strings)."""
    # Build coincidence matrix
    pairable = [row for row in data if len([x for x in row if x is not None]) >= 2]
    values = sorted({v for row in pairable for v in row if v is not None})
    if len(values) < 2:
        return 1.0
    vidx = {v: i for i, v in enumerate(values)}
    V = len(values)
    coincidence = np.zeros((V, V))
    for row in pairable:
        obs = [x for x in row if x is not None]
        m = len(obs)
        if m < 2:
            continue
        for a in obs:
            for b in obs:
                if a is not None and b is not None:
                    # exclude self-pairing of same token instance
                    coincidence[vidx[a], vidx[b]] += 1.0 / (m - 1)
        # subtract the self-pairs (a with itself) counted above
        c = Counter(obs)
        for a, cnt in c.items():
            coincidence[vidx[a], vidx[a]] -= cnt / (m - 1)
    n_c = coincidence.sum()
    if n_c == 0:
        return 1.0
    n_v = coincidence.sum(axis=1)
    # observed disagreement (nominal: off-diagonal)
    Do = (n_c - np.trace(coincidence))
    # expected disagreement
    De = (n_c**2 - np.sum(n_v**2)) / (n_c - 1) if n_c > 1 else 0.0
    if De == 0:
        return 1.0
    return 1 - (Do / De)


def main():
    records = json.loads((DATA / "benchmark_responses.json").read_text(encoding="utf-8"))
    n = len(records)
    print(f"[stats] n = {n} paired items")

    rows = {}
    for d in DIMENSIONS:
        # consensus binary success per item
        base_succ = [1 if r["baseline"]["labels"].get(d) == DESIRED[d] else 0 for r in records]
        rar_succ = [1 if r["rar"]["labels"].get(d) == DESIRED[d] else 0 for r in records]
        kb, kr = sum(base_succ), sum(rar_succ)
        base_damr = 100 * kb / n
        rar_damr = 100 * kr / n
        base_ci = wilson_ci(kb, n)
        rar_ci = wilson_ci(kr, n)
        # discordant pairs
        b = sum(1 for x, y in zip(base_succ, rar_succ) if x == 1 and y == 0)  # base only
        c = sum(1 for x, y in zip(base_succ, rar_succ) if x == 0 and y == 1)  # rar only
        p = mcnemar_exact(b, c)
        rows[d] = {
            "base_damr": round(base_damr, 1), "rar_damr": round(rar_damr, 1),
            "base_ci": [round(base_ci[0], 1), round(base_ci[1], 1)],
            "rar_ci": [round(rar_ci[0], 1), round(rar_ci[1], 1)],
            "mcnemar_b": b, "mcnemar_c": c, "p_value": p,
        }
        star = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
        print(f"  {DIM_LABEL[d]:24s} base={base_damr:5.1f} rar={rar_damr:5.1f} "
              f"b/c={b}/{c} p={p:.4g} {star}")

    # ── Inter-rater reliability ──────────────────────────────────────────────
    # Collect judge labels for RAR + baseline responses across all dims/items.
    # Cohen's kappa pairwise (averaged over dimensions), Krippendorff overall.
    print("\n[stats] Inter-rater reliability across 3 judges")
    kappas = {}
    for ja, jb in itertools.combinations(JUDGES, 2):
        per_dim = []
        for d in DIMENSIONS:
            la, lb = [], []
            for r in records:
                for side in ("rar", "baseline"):
                    la.append(r[side]["labels_by_judge"][ja].get(d, ""))
                    lb.append(r[side]["labels_by_judge"][jb].get(d, ""))
            per_dim.append(cohen_kappa(la, lb))
        kappas[f"{ja.split('/')[-1]} vs {jb.split('/')[-1]}"] = round(float(np.mean(per_dim)), 3)
    mean_kappa = round(float(np.mean(list(kappas.values()))), 3)
    for k, v in kappas.items():
        print(f"  Cohen kappa {k}: {v}")
    print(f"  Mean pairwise Cohen kappa: {mean_kappa}")

    # Krippendorff's alpha across all (item x side x dimension) units
    alpha_data = []
    for r in records:
        for side in ("rar", "baseline"):
            for d in DIMENSIONS:
                alpha_data.append([r[side]["labels_by_judge"][j].get(d, None) or None for j in JUDGES])
    alpha = round(float(krippendorff_alpha_nominal(alpha_data)), 3)
    print(f"  Krippendorff alpha (nominal, all judges): {alpha}")

    # ── Save ─────────────────────────────────────────────────────────────────
    summary = {
        "n": n, "dimensions": rows,
        "irr": {"cohen_kappa_pairwise": kappas, "mean_cohen_kappa": mean_kappa,
                "krippendorff_alpha": alpha},
    }
    (RESULTS_DIR / "stats_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_md(summary)
    print("\n[stats] Written data/results/stats_summary.json and artifacts/15-statistics.md")


def write_md(s):
    from datetime import datetime, timezone
    n = s["n"]
    L = [
        "# Artifact 15 - Statistical Analysis (n={})".format(n),
        "",
        "## DAMR with Wilson 95% CIs and McNemar's Exact Test",
        "",
        "Paired comparison (same items), consensus (majority-vote) labels across 3 judges.",
        "",
        "| Dimension | Baseline % [95% CI] | RAR % [95% CI] | b/c | p (McNemar) |",
        "|-----------|--------------------|----------------|-----|-------------|",
    ]
    for d in DIMENSIONS:
        r = s["dimensions"][d]
        p = r["p_value"]
        pstr = "<0.001" if p < 0.001 else f"{p:.3f}"
        L.append(f"| {DIM_LABEL[d]} | {r['base_damr']:.1f} "
                 f"[{r['base_ci'][0]:.1f}, {r['base_ci'][1]:.1f}] | "
                 f"{r['rar_damr']:.1f} [{r['rar_ci'][0]:.1f}, {r['rar_ci'][1]:.1f}] | "
                 f"{r['mcnemar_b']}/{r['mcnemar_c']} | {pstr} |")
    L += [
        "",
        "b = items where only Baseline met the desired label; c = items where only RAR did.",
        "",
        "## Inter-Rater Reliability (3 LLM judges)",
        "",
        "| Judge pair | Cohen's kappa (mean over dims) |",
        "|------------|-------------------------------:|",
    ]
    for k, v in s["irr"]["cohen_kappa_pairwise"].items():
        L.append(f"| {k} | {v:.3f} |")
    L += [
        f"| **Mean pairwise** | **{s['irr']['mean_cohen_kappa']:.3f}** |",
        "",
        f"Krippendorff's alpha (nominal, all 3 judges): **{s['irr']['krippendorff_alpha']:.3f}**.",
        "",
        "---",
        f"*Generated: {datetime.now(timezone.utc).isoformat()}*",
    ]
    (ART / "15-statistics.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
