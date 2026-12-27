"""Versioned evaluation/statistics services (M4)."""
from amxfl.evaluation.benchmark_v2 import (
    ANALYSIS_VERSION,
    DIMENSIONS,
    JUDGES,
    run_evaluation_v2,
)
from amxfl.evaluation.benchmark_v3 import run_evaluation_v3
from amxfl.evaluation.equity_v2 import (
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
from amxfl.evaluation.statistics import (
    Z_95,
    aggregate_numeric,
    cohen_kappa,
    krippendorff_alpha_nominal,
    mcnemar_exact,
    quantile,
    wilson_interval,
)

__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_THRESHOLD",
    "DIMENSIONS",
    "JUDGES",
    "PARTICIPANTS",
    "STRESS_TEST_VERSION",
    "TOKEN_EQUITY_METRIC_VERSION",
    "Z_95",
    "aggregate_numeric",
    "apply_rar_equity_v2",
    "cohen_kappa",
    "generate_group",
    "krippendorff_alpha_nominal",
    "lowest_contributor",
    "mcnemar_exact",
    "quantile",
    "run_equity_stress_v2",
    "run_evaluation_v2",
    "run_evaluation_v3",
    "token_weighted_entropy_v2",
    "wilson_interval",
]
