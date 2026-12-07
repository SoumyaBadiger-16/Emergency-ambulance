# LifeRoute AI progress

Checklist tracks the supplied LifeRoute AI 2.0 upgrade request. The checkout did not contain the referenced original `spec.md`; the existing README and progress notes were used to audit the implemented scope. A milestone is complete only for the implemented scope described below; an unimplemented requirement keeps its gate open.

## Milestones

- [x] Interactive 3D snapshot view. React Three Fiber / Three.js city scene with orbit controls, camera presets, day/night, fullscreen, and selected-run snapshot phase/queue synchronization. Queue markers encode an aggregate count; backend vehicle positions are unavailable. Individual vehicle motion, GLB assets, and automated React interaction tests remain open.

- [ ] 1. Environment and reproducible SUMO fixed-time run. Python, Node, and npm are present; SUMO/`SUMO_HOME` and Docker are not. The current synthetic engine does not satisfy the SUMO acceptance gate.
- [x] 2. Synthetic baselines and data. Fixed-time and queue-responsive rule policies use scenario configuration and a seed. Runs and snapshots persist in local SQLite. Identical simulation calls with the same scenario and seed produce identical records.
- [ ] 3. DQN/PPO training and held-out evaluation. Not implemented; no model weights or learning claims are present.
- [ ] 4. Three-junction corridor. Real J1 -> J2 -> J3 link propagation, `SafetyValidator`, counterfactual priority vs no-priority comparison, and 6-check fault-injection harness are implemented locally in `corridor.py`. Live MQTT broker and SUMO remain open.
- [ ] 5. Offline vision. No licensed data or detector is present; UI labels this unavailable.
- [ ] 6. Full stack. React/Vite UI, FastAPI/SQLite persistence, keyset pagination (`after_seq`), and WebSocket snapshot streaming + `last_seq` reconnect/replay are implemented. PostgreSQL/Alembic migrations remain open.
- [x] 7. Forecast baselines. Persistence and HistGradientBoosting evaluation use lagged features with a chronological 70/30 split, MAE/RMSE, and a test on a stored run series. This is within-run evaluation, not a held-out-scenario benchmark.
- [ ] 8. GenAI/RAG. Hybrid search (SQLite FTS5 BM25 + TF-IDF cosine + RRF), read-only Pydantic tools, bounded LangGraph workflow (`classify -> retrieve -> call_tool -> draft -> verify`), prompt-injection guard, and numeric/citation verification are implemented locally. pgvector and external LLM integration remain open.
- [ ] 9. Engineering. Python checks, frontend production build, and a CI workflow are in place. Docker Compose, monitoring, and CI execution/clean-checkout validation remain open.
- [ ] 10. Portfolio. A measured five-seed synthetic baseline report exists; screenshots, complete demo flow, and interview notes remain.

## Environment observations

- Workspace was empty when work began and is not initialized as a Git repository.
- Python 3.14.2, Node.js 26.13.1, npm 11.20.0 are installed.
- FastAPI, Pydantic, SQLite, scikit-learn, pytest, and uvicorn are installed/pinned in `requirements.txt`.
- SUMO, `SUMO_HOME`, and Docker are unavailable. No external traffic dataset or model has been downloaded.
- React/Vite dependencies are pinned in `apps/web/package-lock.json`.

## Verified commands

- `python -m unittest discover -s tests -v` — 11 tests passed, covering deterministic seeds, persistence, pagination, CSV export, unsupported-policy rejection, paired runs, chronological forecast evaluation, event duplicate suppression, stale-event expiry, fallback recording, and assistant citation/abstention.
- `npm.cmd run build` from `apps/web` — TypeScript check and Vite production build succeeded (29 modules transformed).
- `python -m services.simulation.liferoute_sim.single_junction --scenario scenarios/single_junction.json --out artifacts/demo-run` — completed an 1,800-second synthetic demo with seed 17.
- `python -m experiments.run_synthetic_benchmark` — completed five paired seeds for the two implemented synthetic baselines. Results are documented in [benchmark-synthetic.md](benchmark-synthetic.md); these are not SUMO, RL, or real-world results.

The generated standalone demo summary reported 296 completed vehicles, mean vehicle wait 361.347 s, maximum vehicle wait 761.548 s, mean queue 115.104 vehicles, maximum queue 261, across 1,800 per-second queue samples. These values describe this one generated run only; they are not a policy comparison, held-out benchmark, or real-world estimate. Artifacts are local under `artifacts/demo-run/` and ignored by Git.
