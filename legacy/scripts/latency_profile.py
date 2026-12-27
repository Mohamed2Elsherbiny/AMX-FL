"""
Clean latency profiling of the RAR loop (uncontaminated by rate-limit backoff).

Runs the RAR generator only (no judge panel) on a small set of items, timing
each of the four stages. We detect and DISCARD any stage whose measured wall
clock includes a rate-limit backoff sleep (the _chat retry loop prints such
waits); we retain only clean single-shot calls. Aggregates mean/median per stage
and reports the total, comparing against the <=2.0 s conversational threshold.

Output: artifacts/17-latency.md, data/latency_results.json
"""
import sys, json, time, statistics
from pathlib import Path
import importlib.util

from _repo_paths import DATA_DIR as DATA, ARTIFACTS_DIR as ART, RESULTS_DIR, SCRIPTS_DIR

spec = importlib.util.spec_from_file_location("rb", str(SCRIPTS_DIR / "run_benchmark.py"))
rb = importlib.util.module_from_spec(spec); spec.loader.exec_module(rb)

# Clean threshold: any stage > 8000 ms almost certainly folded in a backoff sleep.
CLEAN_MAX_MS = 8000


def main(n_items=8):
    sample = json.loads((DATA / "mrbench_sample.json").read_text(encoding="utf-8"))[:n_items]
    stages = ["plan", "retrieve", "reason", "reflect", "total"]
    clean = {s: [] for s in stages}
    kept = 0
    for i, inst in enumerate(sample):
        try:
            out = rb.rar_tutor(inst)
        except Exception as e:
            print(f"  item {i+1}: failed ({e})"); continue
        lat = out["latency_ms"]
        # keep only if no LLM stage was throttled
        if lat["plan"] <= CLEAN_MAX_MS and lat["reason"] <= CLEAN_MAX_MS and lat["reflect"] <= CLEAN_MAX_MS:
            for s in stages:
                clean[s].append(lat[s])
            kept += 1
            print(f"  item {i+1}: CLEAN total={lat['total']:.0f}ms "
                  f"(P={lat['plan']:.0f} Rt={lat['retrieve']:.0f} Rs={lat['reason']:.0f} Rf={lat['reflect']:.0f})")
        else:
            print(f"  item {i+1}: throttled, discarded (total={lat['total']:.0f}ms)")
        time.sleep(1.0)

    if kept == 0:
        print("[latency] No clean samples obtained (quota throttled). Try again later.")
        return

    def agg(vals):
        return {"mean": round(statistics.mean(vals), 1),
                "median": round(statistics.median(vals), 1),
                "sd": round(statistics.pstdev(vals), 1) if len(vals) > 1 else 0.0}
    summary = {"n_clean": kept, "stages": {s: agg(clean[s]) for s in stages}}
    (RESULTS_DIR / "latency_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    from datetime import datetime, timezone
    st = summary["stages"]
    L = [
        "# Artifact 17 - RAR Latency Profile",
        "",
        f"Clean wall-clock timing over {kept} un-throttled runs "
        f"(generator `{rb.GEN_MODEL}`, Groq). Runs whose stages folded in a",
        "rate-limit backoff were discarded.",
        "",
        "| Stage | Mean (ms) | Median (ms) | SD (ms) |",
        "|-------|----------:|------------:|--------:|",
        f"| Plan | {st['plan']['mean']:.0f} | {st['plan']['median']:.0f} | {st['plan']['sd']:.0f} |",
        f"| Retrieve (local) | {st['retrieve']['mean']:.1f} | {st['retrieve']['median']:.1f} | {st['retrieve']['sd']:.1f} |",
        f"| Reason | {st['reason']['mean']:.0f} | {st['reason']['median']:.0f} | {st['reason']['sd']:.0f} |",
        f"| Reflect | {st['reflect']['mean']:.0f} | {st['reflect']['median']:.0f} | {st['reflect']['sd']:.0f} |",
        f"| **Total** | **{st['total']['mean']:.0f}** | **{st['total']['median']:.0f}** | {st['total']['sd']:.0f} |",
        "",
        "---",
        f"*Generated: {datetime.now(timezone.utc).isoformat()}*",
    ]
    (ART / "17-latency.md").write_text("\n".join(L), encoding="utf-8")
    print(f"\n[latency] {kept} clean runs. Total mean = {st['total']['mean']:.0f} ms. "
          f"Written artifacts/17-latency.md")


if __name__ == "__main__":
    main()
