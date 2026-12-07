# ADR 0001: Start with a dependency-free synthetic junction slice

## Status

Accepted for the first local prototype; not a replacement for the SUMO milestone.

## Context

The workspace was empty. Python 3.14.2 and Node.js 26.13.1 were available. The initial PowerShell check could not invoke npm, but `npm.cmd` was available after a follow-up check. SUMO and Docker were unavailable. The specification requires a reproducible simulator run and explicitly forbids fabricated metrics.

## Decision

Implement a small deterministic, standard-library-only single-junction simulator that records each generated vehicle's arrival and departure, and derives measured wait and queue values from those events. Label all generated demand synthetic. Keep the SUMO integration acceptance gate open until SUMO is installed and an actual SUMO run is verified.

## Consequences

- The prototype can run without paid APIs, GPU, or Python packages.
- It supports seed/config reproducibility and a real CSV artifact from the local simulation.
- It does not validate SUMO, traffic-policy safety, RL, or real-world performance.
