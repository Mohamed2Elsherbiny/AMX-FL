"""CLI entry point: ``python -m amxfl.evaluation``."""
from __future__ import annotations

import argparse
from pathlib import Path

from amxfl.evaluation.benchmark_v2 import run_evaluation_v2
from amxfl.evaluation.benchmark_v3 import run_evaluation_v3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Generate deterministic AMX-FL evaluation/statistics outputs "
            "(v2 default, or v3 with the saved re-judge supplement)."
        )
    )
    parser.add_argument(
        "--version",
        choices=("2", "3"),
        default="2",
        help="Versioned pipeline to run (default: 2)",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Frozen v1 root (default: benchmarks/v1)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Versioned output root (default: benchmarks/v2 or benchmarks/v3)",
    )
    parser.add_argument(
        "--rejudge",
        type=Path,
        default=None,
        help=(
            "v3 re-judge capture path (default: "
            "benchmarks/v3/rejudge/raw_judge_responses_v3.json; v3 only)"
        ),
    )
    args = parser.parse_args(argv)
    if args.version == "2":
        if args.rejudge is not None:
            parser.error("--rejudge is only valid with --version 3")
        result = run_evaluation_v2(input_root=args.input, output_root=args.output)
        stats = result["stats"]
        print(
            f"[evaluation-v2] wrote outputs: n={stats['n_records']} records, "
            f"{stats['n_unique_qids']} unique qids, "
            f"baseline mean={stats['overall']['baseline_mean_damr']}, "
            f"RAR mean={stats['overall']['rar_mean_damr']}"
        )
        return 0
    result = run_evaluation_v3(
        input_root=args.input,
        output_root=args.output,
        rejudge_input_path=args.rejudge,
    )
    stats = result["stats"]
    print(
        f"[evaluation-v3] wrote outputs: n={stats['n_records']} records, "
        f"{stats['n_unique_qids']} unique qids, "
        f"baseline mean={stats['overall']['baseline_mean_damr']}, "
        f"RAR mean={stats['overall']['rar_mean_damr']}, "
        f"missing cells={stats['judge_label_summary']['missing_judge_cells']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
