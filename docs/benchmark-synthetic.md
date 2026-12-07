# Synthetic baseline experiment

**DEMO: generated synthetic demand; LifeRoute event simulator; not SUMO.**

Reproduce with `python -m experiments.run_synthetic_benchmark`. The command uses the scenario configuration in `scenarios/single_junction.json`, five explicit arrival seeds (101, 202, 303, 404, 505), and paired `fixed_time` / `rule_adaptive` runs. Raw per-seed records are written to the ignored artifact `artifacts/benchmarks/synthetic-baselines.json`.

## Measured results

Each cell is the mean across five runs ± sample standard deviation. Wait is seconds per completed synthetic vehicle; queue is vehicles per per-second snapshot. Throughput counts vehicles completed during each 1,800-second simulation.

| Policy | Mean vehicle wait (s) | Maximum wait (s) | Mean queue (vehicles) | Maximum queue (vehicles) | Completed vehicles |
|---|---:|---:|---:|---:|---:|
| Fixed-time | 385.612 ± 33.717 | 761.395 ± 25.471 | 117.874 ± 5.657 | 237.600 ± 12.341 | 296.4 ± 2.702 |
| Queue-responsive rule | 312.871 ± 24.976 | 620.447 ± 19.381 | 93.546 ± 4.533 | 182.600 ± 14.977 | 353.2 ± 4.494 |

Paired fixed-minus-rule mean-wait differences were 80.949, 77.158, 62.386, 81.021, and 62.187 seconds for seeds 101, 202, 303, 404, and 505. The mean paired difference was 72.740 s (sample standard deviation 9.670 s).

## Limits

These measurements describe only the current one-queue synthetic model. The rule extends green duration by a capped function of queued vehicles. There is no competing approach, SUMO network, trained RL policy, held-out traffic demand, or real-world validation. The figures do not establish that the heuristic is generally better or safe for roads.
