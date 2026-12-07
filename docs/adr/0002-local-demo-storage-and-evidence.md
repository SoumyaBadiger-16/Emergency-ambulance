# ADR 0002: Keep the local demo self-contained

## Status

Accepted for the runnable prototype; not the production architecture from the specification.

## Context

SUMO, Docker, PostgreSQL, a licensed vision dataset, and trained learning models are unavailable. The project still needs a runnable end-to-end local path without network services.

## Decision

Use FastAPI with SQLite for local run records and snapshots, React/Vite for the browser console, and deterministic experiment-derived answers for the assistant. Keep model, vision, PostgreSQL, pgvector, broker, and SUMO status explicit in the UI and milestone checklist. Persist synthetic output only, and compare policies only when scenario and seed match.

## Consequences

- A clean local demo can run with the pinned Python and npm dependencies.
- The current local store is not interchangeable with PostgreSQL migrations, and snapshots are not streamed over WebSockets.
- Assistant answers remain reproducible and read-only but do not provide document RAG or LLM reasoning.
- Later adoption of SUMO/RL/vision requires actual runtime, data provenance, and measured evaluation before those UI states change.
