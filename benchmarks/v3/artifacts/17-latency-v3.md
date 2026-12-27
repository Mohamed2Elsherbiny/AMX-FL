# Artifact 17 v3 - Latency Summary

## Primary analysis (no post-hoc exclusion)

All records in the frozen response snapshot (n=42) are included. Latency is reported in milliseconds. Judge-label re-judging in v3 does not affect this label-independent analysis.

| Stage | Mean | Median | SD | Min | P90 | P95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|
| plan | 1576.3 | 1393.9 | 505.3 | 979.1 | 2238.8 | 2620.1 | 3185.9 |
| retrieve | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| reason | 7992.0 | 6716.7 | 13389.2 | 1170.9 | 9112.7 | 10655.6 | 91818.4 |
| reflect | 14611.2 | 6233.1 | 55777.0 | 1117.2 | 8379.5 | 9743.2 | 371483.2 |
| total | 24179.5 | 14473.0 | 68914.4 | 3550.4 | 18539.2 | 19249.6 | 464606.2 |

## Sensitivity: legacy <=3000 ms clean subset

The legacy filter retains only n=5 records; it is reported transparently as a sensitivity subset, not the primary estimate.

| Stage | n | Mean | Median | SD |
|---|---:|---:|---:|---:|
| plan | 5 | 1166.7 | 1066.3 | 180.8 |
| retrieve | 5 | 0.0 | 0.0 | 0.0 |
| reason | 5 | 1293.0 | 1317.2 | 94.4 |
| reflect | 5 | 1510.4 | 1485.1 | 333.1 |
| total | 5 | 3970.1 | 3874.9 | 455.7 |

## Cost

Status: `not_available_in_v1_records` - v1 response records contain no token-usage or cost fields; cost is not estimated or fabricated.

---
*Generated deterministically by `amxfl.evaluation` v3.0.0.*
