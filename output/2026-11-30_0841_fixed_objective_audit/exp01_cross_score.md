# Cross-scoring feasible wave plans

Both arms completed all six Phase 1 waves with zero off-chart interventions. This audit replays their saved edit chains and verifies the hard wave checks, reference times, FAF times and operational costs. Chart-only replay was evaluated in the parent ablation. The mixed portfolios have no extracted chart.

All scores use the priced run’s fixed objective, including its actual occupancy normalization. Lower is better.

- Zero-price plans: 52706.88416
- Priced plans: 52729.41664
- Lowest of 64 feasible whole-wave combinations: 52649.36212
- Priced-arm waves in the lowest-scoring combination: burst_00_KDFW_18R_w023_burst, burst_02_KDFW_18R_w014_burst, nominal_02_KDFW_18R_w000_nominal

## Single-wave replacements at the final priced incumbent

Each row replaces the priced solution with its zero-price counterpart. A negative surrogate change meets the MM improvement test. The surrogate column is a per-wave difference; the true objective column includes the bank mean.

| Wave | Surrogate change | True objective change |
|---|---:|---:|
| burst_00_KDFW_18R_w023_burst | 1093.5283 | 33.8070 |
| burst_01_KDFW_18R_w038_burst | 991.2747 | -15.6320 |
| burst_02_KDFW_18R_w014_burst | 1167.3773 | 71.5117 |
| nominal_00_KDFW_18R_w020_burst | 37.0281 | -7.2555 |
| nominal_01_KDFW_18R_w016_nominal | 334.0474 | -41.2584 |
| nominal_02_KDFW_18R_w000_nominal | 467.8516 | -3.7917 |
