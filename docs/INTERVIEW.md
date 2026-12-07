# LifeRoute AI — Interview & Study Notes

Use this file during the study loop: log bugs/failures you hit, refine your 2-minute walkthrough, and practice answering questions without notes using **only measured numbers from this repository**.

---

## 1. The 30-Second Pitch

> "LifeRoute AI is a software-only traffic digital twin. I compare fixed-time and queue-responsive signal policies on identical synthetic demand using paired seeds, simulate a virtual three-junction emergency corridor with an independent safety validator and unreliable-messaging fault tests, evaluate chronological queue-forecast baselines against persistence, stream persisted snapshots over WebSockets with sequence-based reconnect, and provide a read-only hybrid-RAG LangGraph copilot that verifies every number and citation before responding—or abstains when evidence is missing."

---

## 2. Two-Minute Walkthrough Order

1. **Problem & Safety Boundary:** Why real road testing is unsafe; simulation is the only actuator; all vehicle IDs (`SYN-*`) and demand are synthetic; relative policy comparisons only. The Three.js city is synthetic geometry; snapshots currently contain aggregate queue and signal state, not vehicle trajectories.
2. **Reproducible Baselines (`single_junction.py` & `run_synthetic_benchmark.py`):** Paired-seed evaluation (`fixed_time` vs. `rule_adaptive`), tracking mean wait, max wait (starvation), queue length, and completed vehicles.
3. **3-Junction Corridor & Safety Validator (`corridor.py`):** Virtual `J1 -> J2 -> J3` link propagation with main-corridor and cross-street queues. Emergency requests follow a strict state machine (`requested -> validated -> active -> completed/expired/fallback`), and every phase change passes an independent `SafetyValidator` enforcing `min_green`, `yellow` clearance, and `max_hold`. Report both emergency travel time savings *and* cross-street wait trade-off.
4. **Messaging Reliability Harness:** Local fault injection proving QoS-1 style idempotency (`UNIQUE(run_id, event_key)`), stale event rejection (TTL), out-of-order sequence rejection, illegal transition rejection, and broker-loss fallback resuming normal signal control.
5. **Full-Stack Observability:** FastAPI + SQLite persistence, keyset snapshot pagination (`after_seq`), and WebSocket streaming (`/api/v1/ws/runs/{run_id}?last_seq=...`) with exponential backoff and gap resync in React (`useRunStream`).
6. **Forecasting:** Lagged queue features with strict chronological 70/30 split comparing `HistGradientBoostingRegressor` against persistence (MAE & RMSE).
7. **Grounded GenAI Copilot:** Hybrid search (SQLite FTS5 BM25 + TF-IDF cosine similarity fused via RRF), read-only Pydantic-validated tools, bounded LangGraph workflow (`classify -> retrieve -> call_tool -> draft -> verify`), prompt-injection filtering, and deterministic numeric-claim + citation verification.
8. **Honest Limitations:** No SUMO/SUMO-RL installed yet, no RL weights trained, no licensed vision dataset/detector, SQLite local store instead of PostgreSQL+pgvector, and no live broker or traffic controller.

The 3D presentation supports orbit, zoom, pan, top/isometric/street camera presets, day/night styling, fullscreen, and recorded snapshot scrubbing. Vehicle-shaped markers show queue count only and are not individual simulated vehicles. The model lab remains an honest unavailable gate while no detector/model output is configured.

---

## 3. What Broke & What I Learned (Study Log)

> Add an entry every time you hit a bug, break a component on purpose, or discover a subtlety.

### Entry 1 — Initial PowerShell tooling & environment reality check
- **Situation:** Started from an empty workspace without SUMO, Docker, or PostgreSQL installed.
- **What broke / gap:** Could not run SUMO-RL or Docker Compose directly.
- **Action / Fix:** Built a deterministic Python event simulator first (`ADR 0001`), kept the SUMO milestone gate explicitly open in `docs/PROGRESS.md`, and prevented fabricated metrics in the UI.
- **Interview takeaway:** Never pretend a mock/synthetic engine is SUMO; separate the domain abstractions (paired seeds, safety validator, state machine) cleanly so real SUMO can drop in behind the same runner contract.

### Entry 2 — _(Your next experiment: try breaking sequence numbers, numeric verifier, or min_green!)_
- **Situation:**
- **What broke:**
- **Action / Fix:**
- **Interview takeaway:**

---

## 4. Practice Drill Checklist (Part D)

Mark each question `[x]` once you can explain it aloud in under 90 seconds without looking at notes:

- [ ] Why a digital twin and synthetic demand? What is the biggest limitation?
- [ ] How do you guarantee deterministic runs across seeds?
- [ ] Why compare against a rule-based heuristic in addition to fixed-time?
- [ ] How does your `SafetyValidator` prevent unsafe or starving overrides during emergency preemption?
- [ ] How does QoS 1 + idempotency key differ from MQTT QoS 2, and how is idempotency enforced in SQLite/Postgres?
- [ ] Why use keyset pagination (`seq > cursor`) instead of `OFFSET` for snapshots?
- [ ] How does WebSocket reconnect avoid missing or duplicating snapshots?
- [ ] Why split time-series forecasting chronologically instead of randomly? Why always include a persistence baseline?
- [ ] Why hybrid search (BM25 + dense vectors + RRF) instead of cosine similarity alone?
- [ ] How does the numeric-claim verifier catch LLM/draft hallucinations, and how do you defend against prompt injection?
