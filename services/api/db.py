"""SQLite persistence for the local demo. PostgreSQL remains the deployment target."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DB_PATH = Path(os.getenv("LIFEROUTE_DB", "data/liferoute.sqlite3"))


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS runs (
          id TEXT PRIMARY KEY, scenario TEXT NOT NULL, policy TEXT NOT NULL,
          seed INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
          config_json TEXT NOT NULL, metrics_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS snapshots (
          run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
          seq INTEGER NOT NULL, sim_time_s INTEGER NOT NULL, phase TEXT NOT NULL,
          queue_count INTEGER NOT NULL, mean_wait_s REAL NOT NULL,
          PRIMARY KEY(run_id, seq)
        );
        CREATE TABLE IF NOT EXISTS vehicle_frames (
          run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
          seq INTEGER NOT NULL,
          sim_time_s INTEGER NOT NULL,
          frame_json TEXT NOT NULL,
          PRIMARY KEY(run_id, seq)
        );
        CREATE TABLE IF NOT EXISTS emergency_events (
          id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
          event_key TEXT NOT NULL, synthetic_vehicle_id TEXT NOT NULL, status TEXT NOT NULL,
          sim_time_s REAL NOT NULL, details_json TEXT NOT NULL,
          UNIQUE(run_id, event_key)
        );
        CREATE TABLE IF NOT EXISTS doc_chunks (
          id TEXT PRIMARY KEY,
          document_id TEXT NOT NULL,
          source TEXT NOT NULL,
          section TEXT NOT NULL,
          run_id TEXT,
          content TEXT NOT NULL,
          vector_json TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS doc_chunks_fts USING fts5(
          chunk_id UNINDEXED,
          source,
          section,
          content
        );
        CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at);
        CREATE INDEX IF NOT EXISTS idx_snapshots_run_time ON snapshots(run_id, sim_time_s);
        CREATE INDEX IF NOT EXISTS idx_frames_run_time ON vehicle_frames(run_id, sim_time_s);
        CREATE INDEX IF NOT EXISTS idx_doc_chunks_run ON doc_chunks(run_id);
        """)


def json_value(value: str):
    return json.loads(value)
