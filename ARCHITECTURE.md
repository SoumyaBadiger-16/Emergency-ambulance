# LifeRoute AI architecture

LifeRoute AI is a local research demonstrator. The FastAPI service is the authority for simulation runs, stored snapshots, metrics, and emergency corridor events. SQLite persists those records. The React client reads the API and never sends commands to external infrastructure.

## Runtime flow

```text
React / Vite ── HTTP ──> FastAPI ──> synthetic Python simulator
      │                     │                 │
      │                     └── SQLite <──────┘
      ├── WebSocket snapshots (seq, virtual time, phase, queue, wait)
      └── Three.js view (visualizes snapshot values; geometry is synthetic)
```

The digital twin interpolates no authoritative vehicle positions because the current API does not expose them. Its vehicle-shaped markers are a visual encoding of the aggregate queue count. The central signal uses the recorded snapshot phase. Building and road geometry is a clearly labeled synthetic backdrop. A missing snapshot is shown as unavailable rather than filled with generated traffic activity.

## Existing backend capabilities

- Reproducible fixed-time and queue-responsive single-junction runs.
- Persisted per-second snapshots and summary metrics.
- WebSocket batch streaming, sequence resynchronization, and recorded replay speed.
- Matched-seed comparisons, chronological forecast evaluation, and CSV export.
- A separate synthetic three-junction corridor state-machine demonstration with safety validation and fault checks.
- A deterministic read-only evidence assistant with local document/run retrieval and citations.

Pause/resume, arbitrary timeline seeking in a live run, per-vehicle trajectory output, trained detection, live camera feeds, LLM hosting, and real signal control are not implemented. The UI timeline selects already stored snapshots; the replay control streams a completed run. The assistant is read-only and all control actions stay within the local synthetic simulator.

## Frontend decisions

- React Three Fiber and Drei were added for interactive WebGL rendering, orbit/pan/zoom, and camera presets. This keeps the scene within the existing React application.
- The scene uses simple procedural geometry rather than remote GLB assets. This avoids license uncertainty and network dependence while the simulator has only aggregate queue data.
- Snapshot state remains separate from rendering geometry. Only queue count and phase are authoritative; the scene does not imply exact vehicle identity, location, movement, or a model prediction.
- The WebGL renderer uses a reduced device-pixel ratio and bounded queue markers. The mobile layout keeps the scene controls usable; devices unable to create WebGL receive an explanatory fallback.
- Traffic demand and model selection remain limited to implemented API policies. Unsupported pause/resume and trained vision actions are described as unavailable.

## Alternatives and trade-offs

- **Three.js vs. SVG only:** Three.js enables orbit and perspective views with lighting and depth. SVG would be lighter and easier to make deterministic, but would not satisfy the interactive 3D view. The current 3D scene costs more GPU and bundle weight.
- **Procedural geometry vs. downloaded GLB:** Procedural geometry has no third-party asset license or fetch requirement and matches the synthetic nature of the data. It is less realistic than reviewed, optimized city assets.
- **Aggregate markers vs. invented trajectories:** Markers communicate queue magnitude while remaining honest about the backend schema. Actual moving vehicles require a simulator/API extension that emits per-vehicle positions and timestamps.
- **Local evidence assistant vs. hosted LLM:** The deterministic local assistant is auditable and cannot control signals, but it is less conversational than a hosted model.

## Verification

`npm run build` performs strict TypeScript compilation and the Vite production bundle. Backend behavior is covered by `python -m unittest discover -s tests -v`.
