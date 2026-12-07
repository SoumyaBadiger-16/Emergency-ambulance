# LifeRoute AI: How It Actually Works

## A technical guide to the local synthetic traffic research prototype

**Prepared 6 December 2026**  
**Scope:** The code in this repository, not a proposed production design.

> **Safety and evidence boundary.** LifeRoute AI is a local software demonstration. It generates synthetic arrivals, simulates virtual queues, stores local results, and visualizes those results. It is not connected to roads, cameras, dispatch, MQTT, or real signal controllers. No real-world travel or safety claim follows from its output.

## 1. What the application does

LifeRoute AI has two independent synthetic simulation paths. The single-junction engine creates reproducible vehicle arrivals and compares two signal policies. The three-junction corridor engine simulates an emergency vehicle traveling between three virtual junctions, validates phase transitions, and measures the trade-off to other traffic. FastAPI exposes these capabilities to a React browser application. SQLite persists runs, snapshots, and corridor events.

The browser has a Three.js digital twin, experiment and forecast views, emergency analytics, and a read-only evidence assistant. The visual scene is not a separate traffic engine: it reads stored simulation snapshots. Its buildings and streets are synthetic context. The current single-junction API gives the renderer time, phase, total queue count, and mean wait. It does not give the renderer individual vehicle positions or identities. Vehicle-shaped markers therefore encode queue magnitude; they do not move as individually simulated vehicles.

```text
Scenario JSON + seed
       │
       ▼
Python synthetic simulator ──> metrics + timestamped snapshots
       │                                │
       └─────────────── FastAPI ─────────┘
                             │
                    SQLite run records
                             │ HTTP / WebSocket
                             ▼
                    React + Three.js UI
```

## 2. Run it locally

Requirements: Python 3.11 or newer, Node.js 20 or newer, and npm. The repository's README is the source of truth for exact dependency installation.

1. From the repository root, install the Python dependencies and run the API:

   ```powershell
   python -m pip install -r requirements.txt
   python -m uvicorn services.api.main:app --host 127.0.0.1 --port 8000
   ```

2. In a second terminal, install the locked browser dependencies and run Vite:

   ```powershell
   cd "apps/web"
   npm ci
   npm run dev
   ```

3. Open `http://127.0.0.1:5173`. FastAPI's interactive endpoint documentation is at `http://127.0.0.1:8000/docs`.

The UI calls `http://127.0.0.1:8000/api/v1` by default. `VITE_API_BASE` can override that URL at build time. The API binds to loopback in the documented command. SQLite defaults to `data/liferoute.sqlite3`; `LIFEROUTE_DB` can select another local database path.

## 3. Single-junction simulation

### Inputs and repeatability

The default configuration is `scenarios/single_junction.json`: an 1,800 virtual-second run, 18 arrivals per minute, 30 seconds green, 30 seconds red, 2.5-second service headway, and seed 17. The API accepts a seed and one of two policies: `fixed_time` or `rule_adaptive`. Pydantic validation rejects other policies and invalid seeds.

The simulator initializes Python's deterministic `random.Random` with the scenario seed. It generates inter-arrival gaps from an exponential distribution at the configured rate. Each arrival enters one FIFO queue and receives an ID such as `SYN-000123`. Each simulation step represents one virtual second. The queue is not a street network and there are no turning movements or competing approaches in this engine.

### Policy behavior

- **Fixed-time:** the phase is green for the configured green duration and red for the configured red duration, repeating on a fixed cycle. A queued vehicle is served during green when its next service time permits.
- **Queue-responsive rule:** a deterministic heuristic alternates green and red. When starting a green phase, it adds up to 15 seconds based on one quarter of the current queue size. This is a hand-written rule, not a trained model, not reinforcement learning, and not a recommended real signal timing.

Vehicles are served FIFO. The service headway sets the minimum virtual time between departures. A vehicle's wait is departure time minus its generated arrival time. Vehicles still queued at the end have no completed-vehicle wait record.

### Snapshots and metrics

The engine emits one snapshot each virtual second. Each contains simulation time, phase, queue count, and mean elapsed wait among vehicles still waiting. The run summary reports completed-vehicle count, mean and maximum completed-vehicle wait, mean and maximum queue, and the number of per-second queue samples. A `null` mean wait means no vehicle completed.

`POST /api/v1/runs` performs the simulation synchronously, writes its run record and all snapshots, and returns the run. `POST /api/v1/runs/async` creates a queued record, then an in-process worker marks it running, computes the deterministic result, writes snapshots in batches, broadcasts those batches, and marks the run completed. “Async” here refers to the local API worker and streaming experience; it is not a distributed job queue.

### Recorded benchmark in this checkout

`docs/benchmark-synthetic.md` records five paired seed experiments (101, 202, 303, 404, 505), each with both policies on the same configured synthetic scenario. Across those runs, fixed-time mean wait was 385.612 seconds and the queue-responsive rule mean wait was 312.871 seconds. The mean paired fixed-minus-rule difference was 72.740 seconds (sample standard deviation 9.670 seconds). These are measured outputs of this one-queue simulator and these seeds only. They do not prove broad policy superiority, traffic safety, or real-world improvement.

## 4. Three-junction emergency corridor

This is separate from the single-junction engine. Its default JSON scenario lasts 900 virtual seconds, has three main-road junctions and three cross-street queues, uses 24-second links, and spawns a virtual ambulance at second 180. Generated demand and the synthetic emergency vehicle are local to the model. The synthetic ID is `SYN-AMB-001`.

Ordinary main-road vehicles that pass J1 or J2 enter a virtual link and arrive at the next junction after the configured link time. Each junction has a virtual main phase and cross-street phase with yellow clearance between green phases. A safety validator is called before a proposed phase is accepted. It enforces allowed phase ordering, minimum green, yellow clearance, and maximum priority hold. The validator is a software rule in this simulator; it is not a safety certification.

The emergency event state machine accepts ordered transitions such as requested, validated, active, completed, expired, or fallback. It rejects repeated or out-of-order sequence numbers, expires stale events, and rejects illegal transitions. A corridor comparison reruns the same scenario/seed once without priority and once with priority, then reports emergency journey time and cross-street waiting trade-offs. The reliability harness injects local duplicate, stale, out-of-order, illegal-transition, phase-validation, and simulated broker-drop cases. The broker-drop scenario is a code path simulation; no live broker is contacted.

The API persists the coordinated-priority run snapshots and its event history. The page shows the no-priority and priority counterfactual metrics returned from that same corridor call. It does not actuate any external signal.

The corridor API also appends explicit `expired` and `fallback` records at the configured scenario duration to represent stale-event and recovery demonstrations. They are injected evidence for separate validation cases; they are not additional transitions on the successful ambulance trajectory. The returned reliability checks are computed by a local fault-injection harness, not from a live messaging service.

## 5. API and persistence

The FastAPI application is in `services/api/main.py`. Routes are prefixed with `/api/v1`.

| Endpoint | What it does |
|---|---|
| `GET /health` | Reports local API, SQLite, synthetic engine, and WebSocket availability. |
| `GET /scenarios` | Lists checked-in scenario JSON configurations. |
| `POST /runs` | Creates and stores a completed single-junction run. |
| `POST /runs/async` | Queues a local run and streams its snapshots. |
| `GET /runs` and `GET /runs/{id}` | Lists or retrieves persisted run metadata and metrics. |
| `GET /runs/{id}/snapshots` | Reads snapshots with page limit/offset or `after_seq` keyset cursor. |
| `GET /runs/{id}/snapshots.csv` | Downloads recorded snapshot columns as CSV. |
| `GET /comparisons` | Pairs completed baseline runs only when scenario and seed match. |
| `GET /runs/{id}/events` | Reads persisted synthetic corridor state events. |
| `POST /virtual-corridor/demo` | Runs the local corridor counterfactual and reliability checks. |
| `POST /reliability/harness` | Runs local fault-injection checks. |
| `GET /forecasts/{id}` | Returns persistence forecast and optionally within-run evaluation. |
| `GET /assistant/index`, `POST /assistant/reindex` | Inspect or rebuild the local documentation/run index. |
| `POST /assistant/query` | Ask the deterministic evidence assistant a read-only question. |
| `WS /ws/runs/{id}` | Streams persisted/live snapshot batches with sequence resynchronization and replay. |

`services/api/db.py` initializes SQLite tables for runs, snapshots, emergency events, and document chunks. Snapshot sequence numbers are unique per run. Emergency event keys are unique per run, preventing duplicate persistence. SQLite is the local store; a PostgreSQL migration path is not present. The database and artifacts are local project data.

For a WebSocket run, the browser connects with the latest received sequence. The API first sends any already persisted snapshots after that sequence, then listens for new batches. The React hook deduplicates batches, detects sequence gaps, asks the snapshot endpoint to resynchronize, and reconnects with exponential backoff. Recorded replay sends smaller batches with a delay adjusted by the selected replay speed. Pause and resume controls are not implemented.

## 6. What the 3D view represents

`apps/web/src/components/CityTwin3D.tsx` renders a procedural city with React Three Fiber, Three.js, and Drei. It provides isometric, top-down, and street-level camera presets, orbit/zoom/pan through OrbitControls, a day/night theme, fullscreen, and a lightweight WebGL availability fallback. The component is lazy-loaded so other pages do not load the full 3D dependency stack.

On the digital twin page, the selected run's chosen snapshot supplies the visible simulation time, signal phase, and queue count. Signal color changes with the phase; a bounded number of count markers depicts the aggregate queue. Their layout is illustrative and does not correspond to roads or vehicle positions in the simulation. Roads/buildings are generated visual context, not GIS. There is no ambulance-follow camera because the snapshot data does not contain an ambulance position or trajectory. The backend also does not currently stream an ambulance journey into this single-junction scene.

The scene deliberately does not animate invented traffic that could imply motion inconsistent with simulator output. WebGL rendering has higher device and download costs than the original SVG scene; the app lazy-loads it and caps pixel ratio and queue-marker count. No external GLB models or maps are downloaded.

## 7. Experiments, forecasts, and evidence assistant

### Fair comparisons

The single-junction comparisons page groups completed runs by scenario and seed. A policy pair is shown only when both `fixed_time` and `rule_adaptive` results exist in that group. This holds generated demand constant because the RNG starts from the same seed. Missing policy runs remain unpaired. Differences can be positive or negative; both are meaningful outcomes.

### Forecast evaluation

The forecast endpoint includes a persistence baseline that repeats the last queue value. With evaluation enabled, it forms samples from three queue lags and a target `horizon_s` steps ahead, then splits samples chronologically 70/30. It fits a small `HistGradientBoostingRegressor` and compares MAE/RMSE against persistence on the test tail. This is an evaluation within one stored run's time series, not a held-out scenario or external traffic benchmark. Without evaluation, the forecast itself is a baseline projection and carries no computed error claim.

### Read-only copilot

The assistant is local and deterministic; it does not call an external LLM. `services/api/copilot/rag.py` chunks local Markdown, scenario JSON, and recent run summaries; builds sparse SQLite FTS5 BM25 results and dense TF-IDF cosine results; then fuses ranked lists with Reciprocal Rank Fusion. The graph in `graph.py` classifies the question, retrieves evidence, calls allowlisted Pydantic-validated tools, drafts a response, and verifies numbers and citations. It blocks detected prompt injection and abstains when evidence is insufficient. Its tools can read metrics, compare matched runs, read event history, and search indexed docs. There are no write/control tools, so a question cannot command the signal engine.

The workflow may use the installed LangGraph library; code includes a deterministic fallback state machine if graph construction is unavailable. The checked-in system has no hosted LLM, local LLM server, image model, or camera detector.

## 8. UI guide

- **Overview:** selected stored run, summary measurements, queue chart, run registry, and API health.
- **Digital Twin:** select policy/seed, run or stream the simulator, inspect the 3D city, change view/theme, replay a stored run, and scrub received snapshots. Pause/resume is not supported.
- **Emergency Analytics:** execute the separate three-junction corridor comparison and inspect its persisted synthetic event history and measured trade-offs.
- **Model Lab / vision gate:** reports that no licensed footage or trained detector is loaded. It must not be read as displaying detection results.
- **Traffic Forecasts:** view the persistence forecast and optionally compare it with within-run chronological evaluation.
- **AI Copilot:** ask evidence-based questions about indexed project docs and local stored experiments. Responses include source/run citations or abstain.
- **System Reliability:** run local fault injection and inspect the checks; it does not test a live broker or production network.
- **Experiments:** inspect stored runs and matched-seed comparisons.

## 9. Reproduce and verify

From the repository root:

```powershell
python -m unittest discover -s tests -v
```

Build the frontend from `apps/web`:

```powershell
npm ci
npm run build
```

Run the standalone single-junction artifact generator:

```powershell
python -m services.simulation.liferoute_sim.single_junction --scenario scenarios/single_junction.json --out artifacts/demo-run
```

Run the five-seed paired baseline benchmark:

```powershell
python -m experiments.run_synthetic_benchmark
```

The repository's existing tests cover deterministic simulation, corridor checks, API persistence and pagination, comparisons, forecast evaluation, assistant citation/abstention, and WebSocket behavior. The current checkout does not have a dedicated React component-testing suite.

## 10. What it does not do

- It does not run SUMO or SUMO-RL, train DQN/PPO, or learn signal policies.
- It does not connect to live traffic, traffic cameras, GPS, emergency dispatch, MQTT, or physical signal controllers.
- It does not provide per-vehicle positions to the 3D scene, so there is no faithful vehicle animation or ambulance-follow view.
- It does not contain a licensed vision set, detector weights, CV bounding boxes, or detection performance metrics.
- It does not pause/resume a running simulation. Replay and scrubbing apply to stored snapshots.
- It does not use PostgreSQL/pgvector, a hosted LLM, a production job queue, or a deployed monitoring stack.
- It does not establish that the queue-responsive heuristic is safe or superior outside the recorded synthetic scenarios.

## 11. Code map

| Path | Responsibility |
|---|---|
| `services/simulation/liferoute_sim/single_junction.py` | Seeded one-queue simulator and summary metrics. |
| `services/simulation/liferoute_sim/corridor.py` | Three-junction model, safety validator, emergency state machine, counterfactual, local fault harness. |
| `services/api/main.py` | HTTP/WebSocket routes and orchestration. |
| `services/api/db.py` | SQLite schema and connection lifecycle. |
| `services/api/stream.py` | Async local worker and snapshot broadcaster. |
| `services/api/copilot/` | Local hybrid retrieval, read-only tools, workflow and evidence checks. |
| `apps/web/src/api.ts` | Typed browser API calls. |
| `apps/web/src/useRunStream.ts` | WebSocket reconnect, de-duplication, gap resync and replay. |
| `apps/web/src/components/CityTwin3D.tsx` | Lazy-loaded 3D visualization. |
| `apps/web/src/main.tsx` | Pages and user interaction flow. |
| `scenarios/*.json` | Reproducible synthetic demand configuration. |
| `tests/` | Python simulator, API, corridor, assistant, and stream tests. |

## 12. Glossary

- **Virtual time:** simulation seconds; unrelated to wall-clock travel time.
- **Seed:** deterministic random generator input used to reproduce synthetic arrivals.
- **Snapshot:** one recorded state sample at one virtual second.
- **Paired comparison:** policy runs with the same scenario and seed.
- **Persistence forecast:** predicts a future queue by repeating the last observed value.
- **Safety validator:** local corridor rule gate that rejects disallowed phase transitions.
- **Evidence assistant:** deterministic read-only workflow that grounds answers in indexed local records and documentation.
- **Synthetic:** generated by this software for a repeatable demonstration; not captured from real streets.
