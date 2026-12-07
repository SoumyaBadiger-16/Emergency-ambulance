# LifeRoute AI

LifeRoute AI is a local, software-only mobility research prototype for repeatable experiments on synthetic traffic demand. It compares a fixed-time baseline with a deliberately simple queue-responsive rule, stores simulation output, displays snapshot-driven state in an interactive Three.js city view, evaluates queue forecasts, and records a virtual three-junction emergency event flow.

**It is not a road-ready system.** It has no live traffic, camera, dispatch, broker, or signal-controller connection. Simulation figures describe only the generated scenario. No real-world safety or improvement claim follows from them.

The digital twin's current API provides aggregate queue counts and signal phase snapshots, not per-vehicle coordinates. The 3D view uses count markers to visualize the measured queue; city geometry is synthetic context. Pause/resume, trained computer vision, and individual vehicle tracking are not implemented. See [ARCHITECTURE.md](ARCHITECTURE.md) for design decisions and limitations.

## Run locally

For a code-backed explanation of the simulator, API, database, 3D view, experiments, and limitations, see [LifeRoute_AI_How_It_Works.pdf](LifeRoute_AI_How_It_Works.pdf). Its editable source is [docs/how-it-works.md](docs/how-it-works.md); regenerate the PDF with `python docs/build_how_it_works_pdf.py`.

Requirements: Python 3.11+, Node.js 20+, and npm. SUMO and Docker are not needed for the current synthetic demo, and their acceptance gates remain open.

1. In a terminal at the repository root, install the pinned Python dependencies and start the API:

   ```powershell
   python -m pip install -r requirements.txt
   python -m uvicorn services.api.main:app --host 127.0.0.1 --port 8000
   ```

2. In a second terminal, install the locked frontend dependencies and start Vite:

   ```powershell
   cd apps/web
   npm ci
   npm run dev
   ```

3. Open `http://127.0.0.1:5173`. API docs are at `http://127.0.0.1:8000/docs`.

The API binds to localhost. SQLite data is stored in `data/liferoute.sqlite3`; set `LIFEROUTE_DB` to use another local path. The Vite console calls `http://127.0.0.1:8000/api/v1` unless `VITE_API_BASE` is set at build time.

## First demo flow

- Select **Digital twin**, choose a policy and seed, and start a virtual run.
- Review measured snapshots, mean wait, queue, and stored experiment metadata.
- Repeat with the other baseline using the same seed. The Experiments page reports a paired difference only for matched scenario and seed.
- Export the selected run's snapshots as CSV.
- In **Forecasts**, evaluate the persistence and HistGradientBoosting baselines over a chronological split of the selected run's queue series.
- In **Emergency analytics**, run the local three-junction event state-machine and reliability demonstration. Its simulated event states do not switch signal phases; real broker and controller integrations are absent.
- Ask the evidence assistant about stored run metrics. It uses deterministic local records and abstains on unsupported topics; there is no configured LLM or document RAG index.

## API and tests

The API exposes `/api/v1/health`, `/scenarios`, `/runs`, paginated `/runs/{id}/snapshots`, `/runs/{id}/metrics`, `/comparisons`, `/forecasts/{id}`, `/runs/{id}/events`, `/virtual-corridor/demo`, and `/assistant/query`. FastAPI provides interactive OpenAPI docs.

Run the current backend checks from the repository root:

```powershell
python -m unittest discover -s tests -v
```

Build the frontend from `apps/web`:

```powershell
npm ci
npm run build
```

GitHub Actions runs these Python and frontend checks on pushes and pull requests. SUMO, Docker, and model training are not part of the current CI job.

## Reproducible synthetic CLI

The basic engine can also write standalone CSV/JSON artifacts:

```powershell
python -m services.simulation.liferoute_sim.single_junction --scenario scenarios/single_junction.json --out artifacts/demo-run
```

Vehicle IDs use the synthetic `SYN-` prefix. The scenario file stores its seed and generated-demand parameters. Outputs under `artifacts/` and the local SQLite database are ignored by Git.

## Current implementation limits

- The current queue engine is a small Python event simulation, not Eclipse SUMO or SUMO-RL.
- The rule-adaptive action changes virtual green duration by a capped queue heuristic. It is not trained RL and is not a real timing recommendation.
- Local persistence is SQLite. PostgreSQL/pgvector migrations and deployment Compose are not implemented.
- A single-junction traffic series is used for baseline comparisons and forecasting. The emergency corridor records event states across three virtual labels but does not simulate three interacting traffic junctions or grant signal priority.
- No licensed vision dataset or trained detector is present. Detection pages show this as unavailable.
- The assistant is deterministic, read-only run analytics. There is no document vector index, LangGraph workflow, hosted model, or Ollama configuration.
- WebSocket streaming, pause/replay, DQN/PPO training, forecast evaluation on held-out scenarios, monitoring, and CI remain future work.

See [docs/PROGRESS.md](docs/PROGRESS.md) for acceptance status and [docs/adr/0001-initial-prototype.md](docs/adr/0001-initial-prototype.md) for the initial architecture decision.

The measured five-seed synthetic baseline run is documented in [docs/benchmark-synthetic.md](docs/benchmark-synthetic.md), with its JSON artifact under the ignored `artifacts/benchmarks/` directory after running the command.
