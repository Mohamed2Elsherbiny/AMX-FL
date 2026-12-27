"""
Prepare a small MRBench-style evaluation sample from the public MathDial dataset.

MathDial (Macina et al., 2023, EMNLP Findings) is downloaded from the official
eth-nlped/mathdial GitHub repository. Following the MRBench protocol
(Maurya et al., 2025), we convert each full tutoring dialogue into a
mistake-remediation instance by:
  1. Parsing the |EOM|-separated conversation into (speaker, text) turns.
  2. Truncating the history at the first substantive Student turn (the student's
     initial incorrect solution attempt or an early confusion), so the model
     must generate the *next* tutor response.
  3. Retaining the math problem, the reference (ground-truth) solution, and the
     student's incorrect solution as context.

Output: data/mrbench_sample.json  (a list of task instances)
"""
import csv
import io
import json
import sys
import urllib.request
from pathlib import Path

from _repo_paths import DATA_DIR
DATA_DIR.mkdir(exist_ok=True)

MATHDIAL_TEST_URL = "https://raw.githubusercontent.com/eth-nlped/mathdial/main/data/test.csv"
SAMPLE_SIZE = 100         # expanded benchmark slice (ETR&D revision)
RANDOM_SEED = 42


def download_mathdial() -> str:
    raw_path = DATA_DIR / "mathdial_test.csv"
    if raw_path.exists():
        print(f"[prepare] Using cached {raw_path}")
        return raw_path.read_text(encoding="utf-8", errors="replace")
    print(f"[prepare] Downloading MathDial test set ...")
    req = urllib.request.Request(MATHDIAL_TEST_URL, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", errors="replace")
    raw_path.write_text(data, encoding="utf-8")
    print(f"[prepare] Saved {raw_path} ({len(data)} bytes)")
    return data


def parse_conversation(conv: str):
    """Parse a |EOM|-separated MathDial conversation into (speaker, text) turns."""
    turns = []
    for chunk in conv.split("|EOM|"):
        chunk = chunk.strip()
        if not chunk:
            continue
        # Turns look like "Teacher: (move)text" or "Student: text"
        if chunk.lower().startswith("teacher:"):
            speaker = "Teacher"
            text = chunk[len("teacher:"):].strip()
        elif chunk.lower().startswith("student:"):
            speaker = "Student"
            text = chunk[len("student:"):].strip()
        else:
            # continuation of previous turn
            if turns:
                turns[-1] = (turns[-1][0], (turns[-1][1] + " " + chunk).strip())
            continue
        # strip leading move tags like "(generic)" or "(focus)"
        if text.startswith("("):
            close = text.find(")")
            if 0 < close < 40:
                text = text[close + 1:].strip()
        turns.append((speaker, text))
    return turns


def build_instances(csv_text: str):
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = list(reader)
    instances = []
    for row in rows:
        conv = row.get("conversation", "") or ""
        turns = parse_conversation(conv)
        # Find the first Student turn with a substantive utterance (the mistake).
        cut = None
        for i, (spk, txt) in enumerate(turns):
            if spk == "Student" and len(txt.split()) >= 3:
                cut = i
                break
        if cut is None:
            continue
        history = turns[: cut + 1]  # ends on the student's mistake turn
        # The reference next tutor response (gold) is the following Teacher turn.
        reference = ""
        for spk, txt in turns[cut + 1:]:
            if spk == "Teacher":
                reference = txt
                break
        if not reference:
            continue
        instances.append({
            "qid": row.get("qid", ""),
            "problem": (row.get("question", "") or "").strip(),
            "reference_solution": (row.get("ground_truth", "") or "").strip(),
            "student_incorrect_solution": (row.get("student_incorrect_solution", "") or "").strip(),
            "history": [{"speaker": s, "text": t} for s, t in history],
            "reference_tutor_response": reference,
        })
    return instances


def main():
    csv_text = download_mathdial()
    instances = build_instances(csv_text)
    print(f"[prepare] Built {len(instances)} candidate instances")

    # Deterministic small sample
    import random
    random.seed(RANDOM_SEED)
    random.shuffle(instances)
    sample = instances[:SAMPLE_SIZE]

    out_path = DATA_DIR / "mrbench_sample.json"
    out_path.write_text(json.dumps(sample, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[prepare] Wrote {len(sample)} instances to {out_path}")

    # Show one example
    if sample:
        ex = sample[0]
        print("\n--- Example instance ---")
        print("Problem:", ex["problem"][:120], "...")
        print("History turns:", len(ex["history"]))
        print("Last student turn:", ex["history"][-1]["text"][:120])
        print("Reference tutor response:", ex["reference_tutor_response"][:120])


if __name__ == "__main__":
    main()
