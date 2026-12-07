"""Hybrid document ingestion and retrieval (SQLite FTS5 BM25 + TF-IDF cosine + RRF)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from services.api.db import db

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class RetrievedChunk:
    id: str
    document_id: str
    source: str
    section: str
    run_id: str | None
    content: str
    rrf_score: float
    dense_rank: int | None
    sparse_rank: int | None


def chunk_markdown(document_id: str, source: str, text: str, run_id: str | None = None) -> list[dict[str, Any]]:
    """Split markdown text by heading so each concept/section stays intact."""
    chunks: list[dict[str, Any]] = []
    section = "Overview"
    buf: list[str] = []
    idx = 0

    def flush() -> None:
        nonlocal idx
        body = "\n".join(buf).strip()
        if not body:
            return
        chunks.append(
            {
                "id": f"{document_id}#{idx}",
                "document_id": document_id,
                "source": source,
                "section": section,
                "run_id": run_id,
                "content": body[:1600],
            }
        )
        idx += 1

    for line in text.splitlines():
        heading_match = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if heading_match:
            flush()
            buf = [line]
            section = heading_match.group(2).strip()
        else:
            buf.append(line)
    flush()
    return chunks


def collect_project_chunks() -> list[dict[str, Any]]:
    """Gather project documentation, scenario definitions, and stored run summaries."""
    chunks: list[dict[str, Any]] = []
    doc_paths: list[Path] = []
    readme = ROOT / "README.md"
    if readme.is_file():
        doc_paths.append(readme)
    docs_dir = ROOT / "docs"
    if docs_dir.is_dir():
        doc_paths.extend(sorted(docs_dir.rglob("*.md")))

    for path in doc_paths:
        rel = path.relative_to(ROOT).as_posix()
        chunks.extend(chunk_markdown(rel, rel, path.read_text(encoding="utf-8")))

    scenarios_dir = ROOT / "scenarios"
    if scenarios_dir.is_dir():
        for path in sorted(scenarios_dir.glob("*.json")):
            rel = path.relative_to(ROOT).as_posix()
            chunks.append(
                {
                    "id": f"{rel}#0",
                    "document_id": rel,
                    "source": rel,
                    "section": "Scenario configuration",
                    "run_id": None,
                    "content": path.read_text(encoding="utf-8"),
                }
            )

    with db() as conn:
        run_rows = conn.execute(
            "SELECT id, scenario, policy, seed, status, created_at, metrics_json FROM runs ORDER BY created_at DESC LIMIT 50"
        ).fetchall()

    for row in run_rows:
        metrics = json.loads(row["metrics_json"])
        summary_md = (
            f"# Run {row['id']}\n"
            f"Scenario: {row['scenario']}, Policy: {row['policy']}, Seed: {row['seed']}, Status: {row['status']}.\n"
            f"Completed vehicles: {metrics.get('completed_vehicles')}, "
            f"Mean vehicle wait (s): {metrics.get('mean_vehicle_wait_s')}, "
            f"Max vehicle wait (s): {metrics.get('maximum_vehicle_wait_s')}, "
            f"Mean queue (vehicles): {metrics.get('mean_queue_vehicles')}, "
            f"Max queue (vehicles): {metrics.get('maximum_queue_vehicles')}."
        )
        chunks.extend(
            chunk_markdown(
                document_id=f"run:{row['id']}",
                source=f"run:{row['id'][:8]}",
                text=summary_md,
                run_id=row["id"],
            )
        )
    return chunks


def _ensure_meta_table() -> None:
    with db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rag_meta (key TEXT PRIMARY KEY, value_json TEXT NOT NULL)"
        )


def rebuild_index() -> dict[str, Any]:
    """Re-index project docs and run summaries into SQLite FTS5 + dense TF-IDF vectors."""
    _ensure_meta_table()
    chunks = collect_project_chunks()
    if not chunks:
        return {"indexed_chunks": 0}

    texts = [f"{c['section']}\n{c['content']}" for c in chunks]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), max_features=512, norm="l2")
    matrix = vectorizer.fit_transform(texts).toarray()
    now = datetime.now(timezone.utc).isoformat()

    with db() as conn:
        conn.execute("DELETE FROM doc_chunks")
        conn.execute("DELETE FROM doc_chunks_fts")
        for chunk, vec in zip(chunks, matrix):
            vec_list = [round(float(x), 6) for x in vec]
            conn.execute(
                "INSERT INTO doc_chunks (id, document_id, source, section, run_id, content, vector_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    chunk["id"],
                    chunk["document_id"],
                    chunk["source"],
                    chunk["section"],
                    chunk["run_id"],
                    chunk["content"],
                    json.dumps(vec_list),
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO doc_chunks_fts (chunk_id, source, section, content) VALUES (?, ?, ?, ?)",
                (chunk["id"], chunk["source"], chunk["section"], chunk["content"]),
            )
        vocab = {k: int(v) for k, v in vectorizer.vocabulary_.items()}
        idf = [float(x) for x in vectorizer.idf_]
        conn.execute(
            "INSERT OR REPLACE INTO rag_meta (key, value_json) VALUES (?, ?)",
            ("tfidf_model", json.dumps({"vocabulary": vocab, "idf": idf})),
        )
    return {"indexed_chunks": len(chunks), "indexed_at": now}


def ensure_indexed() -> int:
    """Index docs automatically on first retrieval if empty."""
    with db() as conn:
        count = conn.execute("SELECT count(*) FROM doc_chunks").fetchone()[0]
    if count == 0:
        return rebuild_index()["indexed_chunks"]
    return int(count)


def rrf(rank_lists: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Fuse multiple ranked chunk ID lists via Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for rank, chunk_id in enumerate(ranks, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def _fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
    if not tokens:
        return ""
    return " OR ".join(f'"{tok}"' for tok in tokens[:12])


def _query_vector(query: str, vocab: dict[str, int], idf: list[float]) -> np.ndarray:
    vec = np.zeros(len(idf), dtype=float)
    words = re.findall(r"(?u)\b\w\w+\b", query.lower())
    tokens = list(words) + [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
    for tok in tokens:
        idx = vocab.get(tok)
        if idx is not None:
            vec[idx] += 1.0
    if not np.any(vec):
        return vec
    vec = vec * np.array(idf, dtype=float)
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 0 else vec


def search_hybrid(query: str, run_id: str | None = None, top_k: int = 5) -> list[RetrievedChunk]:
    """Hybrid retrieval: SQLite FTS5 BM25 + TF-IDF cosine similarity fused with RRF."""
    ensure_indexed()
    _ensure_meta_table()
    with db() as conn:
        meta_row = conn.execute("SELECT value_json FROM rag_meta WHERE key='tfidf_model'").fetchone()
        if run_id:
            rows = conn.execute(
                "SELECT id, document_id, source, section, run_id, content, vector_json FROM doc_chunks "
                "WHERE run_id IS NULL OR run_id = ?",
                (run_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, document_id, source, section, run_id, content, vector_json FROM doc_chunks"
            ).fetchall()

        fts_expr = _fts_query(query)
        sparse_ids: list[str] = []
        if fts_expr:
            fts_rows = conn.execute(
                "SELECT chunk_id FROM doc_chunks_fts WHERE doc_chunks_fts MATCH ? ORDER BY bm25(doc_chunks_fts) LIMIT 20",
                (fts_expr,),
            ).fetchall()
            allowed_ids = {r["id"] for r in rows}
            sparse_ids = [r["chunk_id"] for r in fts_rows if r["chunk_id"] in allowed_ids]

    if not rows:
        return []

    by_id = {r["id"]: r for r in rows}
    dense_ids: list[str] = []
    if meta_row:
        model_data = json.loads(meta_row["value_json"])
        qvec = _query_vector(query, model_data["vocabulary"], model_data["idf"])
        if np.any(qvec):
            scored: list[tuple[str, float]] = []
            for r in rows:
                cvec = np.array(json.loads(r["vector_json"]), dtype=float)
                if len(cvec) == len(qvec):
                    sim = float(np.dot(qvec, cvec))
                    if sim > 0 and not math.isnan(sim):
                        scored.append((r["id"], sim))
            scored.sort(key=lambda x: x[1], reverse=True)
            dense_ids = [cid for cid, _ in scored[:20]]

    fused = rrf([dense_ids, sparse_ids], k=60)
    dense_rank_map = {cid: idx for idx, cid in enumerate(dense_ids, start=1)}
    sparse_rank_map = {cid: idx for idx, cid in enumerate(sparse_ids, start=1)}

    results: list[RetrievedChunk] = []
    for cid, score in fused[:top_k]:
        row = by_id[cid]
        results.append(
            RetrievedChunk(
                id=row["id"],
                document_id=row["document_id"],
                source=row["source"],
                section=row["section"],
                run_id=row["run_id"],
                content=row["content"],
                rrf_score=round(score, 6),
                dense_rank=dense_rank_map.get(cid),
                sparse_rank=sparse_rank_map.get(cid),
            )
        )
    return results


def index_stats() -> dict[str, Any]:
    with db() as conn:
        total = conn.execute("SELECT count(*) FROM doc_chunks").fetchone()[0]
        run_docs = conn.execute("SELECT count(*) FROM doc_chunks WHERE run_id IS NOT NULL").fetchone()[0]
    return {"total_chunks": int(total), "run_summary_chunks": int(run_docs), "doc_chunks": int(total - run_docs)}
