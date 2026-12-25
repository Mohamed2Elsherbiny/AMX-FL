"""Offline P5 experiment, ablation, and reproducibility services."""

from amxfl.experiments.ablations import (
    ABLATION_CONFIGS,
    ablation_config,
    run_ablation,
)
from amxfl.experiments.harness import (
    run_config,
    run_e0,
    run_e1,
    run_e2,
    run_e3,
    run_e3_with_recovery,
    run_e4,
)
from amxfl.experiments.models import (
    ABLATION_IDS,
    CONFIG_E0,
    CONFIG_E1,
    CONFIG_E2,
    CONFIG_E3,
    CONFIG_E4,
)
from amxfl.experiments.process import (
    CrossProcessConformance,
    run_cross_process_probe,
    run_profiled_s1,
)
from amxfl.experiments.release import build_p5_release
from amxfl.experiments.s2 import (
    LiveS2Result,
    load_live_provider,
    load_s2_fixtures,
    provenance_hash,
    run_live_s2_fixture,
    run_s2_fixture,
    validate_recorded_response,
    write_live_s2_results,
)
from amxfl.experiments.s3 import RarS3Fixture, load_s3_fixtures, run_s3_rar_fixture
from amxfl.experiments.scenarios import S1_SCENARIO_IDS, S1_SCENARIOS

__all__ = [
    "ABLATION_CONFIGS",
    "ABLATION_IDS",
    "CONFIG_E0",
    "CONFIG_E1",
    "CONFIG_E2",
    "CONFIG_E3",
    "CONFIG_E4",
    "S1_SCENARIOS",
    "S1_SCENARIO_IDS",
    "CrossProcessConformance",
    "LiveS2Result",
    "RarS3Fixture",
    "ablation_config",
    "build_p5_release",
    "load_live_provider",
    "load_s2_fixtures",
    "load_s3_fixtures",
    "provenance_hash",
    "run_ablation",
    "run_config",
    "run_cross_process_probe",
    "run_e0",
    "run_e1",
    "run_e2",
    "run_e3",
    "run_e3_with_recovery",
    "run_e4",
    "run_live_s2_fixture",
    "run_profiled_s1",
    "run_s2_fixture",
    "run_s3_rar_fixture",
    "validate_recorded_response",
    "write_live_s2_results",
]
