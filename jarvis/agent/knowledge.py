"""Local knowledge store. SQLite FTS5. No automatic chat saves.

Semantic rank calls Ollama only when embeddings_reachable is true.
Tests leave that flag off and get keyword search with no similarity score.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.data import memory_dir
from agent.guardrails import assert_memory_path
from agent.tz import MANILA

CATEGORIES = (
    "Technology and AI",
    "Software Development",
    "Cybersecurity",
    "Business Intelligence",
    "Personal Preferences",
    "Research History",
    "Important Discoveries",
)
_COLUMNS = (
    "id",
    "category",
    "title",
    "body",
    "source_url",
    "source_title",
    "retrieved_at",
    "confidence",
    "version",
    "content_hash",
    "status",
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    source_title TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    confidence TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    title,
    body,
    category,
    source_title,
    content='items',
    content_rowid='rowid'
);
CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
    INSERT INTO items_fts(rowid, title, body, category, source_title)
    VALUES (new.rowid, new.title, new.body, new.category, new.source_title);
END;
CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, body, category, source_title)
    VALUES ('delete', old.rowid, old.title, old.body, old.category, old.source_title);
END;
CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, body, category, source_title)
    VALUES ('delete', old.rowid, old.title, old.body, old.category, old.source_title);
    INSERT INTO items_fts(rowid, title, body, category, source_title)
    VALUES (new.rowid, new.title, new.body, new.category, new.source_title);
END;
"""


def content_hash(body: str) -> str:
    normalized = " ".join((body or "").split()).casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def open_store(
    path: Path | None = None,
    *,
    embeddings_reachable: bool = False,
) -> "KnowledgeStore":
    if path is None:
        db = assert_memory_path(memory_dir() / "knowledge.sqlite")
    else:
        db = Path(path)
    return KnowledgeStore(db, embeddings_reachable=embeddings_reachable)


class KnowledgeStore:
    def __init__(self, path: Path, *, embeddings_reachable: bool = False) -> None:
        self.path = Path(path)
        self.embeddings_reachable = embeddings_reachable
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def add(
        self,
        *,
        category: str,
        title: str,
        body: str,
        source_url: str = "",
        source_title: str = "",
        confidence: str = "retrieved",
        status: str = "active",
        retrieved_at: str | None = None,
    ) -> dict[str, Any]:
        if category not in CATEGORIES:
            raise ValueError(f"unknown category: {category}")
        text = (body or "").strip()
        if not text:
            raise ValueError("nothing to store")
        digest = content_hash(text)
        when = retrieved_at or datetime.now(MANILA).isoformat(timespec="seconds")
        with self._lock:
            existing = self._conn.execute(
                "SELECT id, version FROM items WHERE content_hash = ?",
                (digest,),
            ).fetchone()
            if existing:
                version = int(existing["version"]) + 1
                self._conn.execute(
                    """
                    UPDATE items
                    SET category = ?, title = ?, body = ?, source_url = ?,
                        source_title = ?, retrieved_at = ?, confidence = ?,
                        version = ?, status = ?
                    WHERE id = ?
                    """,
                    (
                        category,
                        title.strip() or "Untitled",
                        text,
                        source_url.strip(),
                        source_title.strip(),
                        when,
                        confidence,
                        version,
                        status,
                        existing["id"],
                    ),
                )
                self._conn.commit()
                row = self._fetch(str(existing["id"]))
            else:
                item_id = uuid.uuid4().hex
                self._conn.execute(
                    """
                    INSERT INTO items (
                        id, category, title, body, source_url, source_title,
                        retrieved_at, confidence, version, content_hash, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        item_id,
                        category,
                        title.strip() or "Untitled",
                        text,
                        source_url.strip(),
                        source_title.strip(),
                        when,
                        confidence,
                        digest,
                        status,
                    ),
                )
                self._conn.commit()
                row = self._fetch(item_id)
        if row is None:
            raise RuntimeError("knowledge row missing after write")
        return row

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM items ORDER BY retrieved_at DESC LIMIT ?",
                (max(1, limit),),
            ).fetchall()
        return [_row_dict(row) for row in rows]

    def get(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._fetch(item_id)

    def delete(self, item_id: str) -> bool:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    def search(self, query: str, *, limit: int = 8) -> dict[str, Any]:
        """Keyword FTS unless embeddings were explicitly marked reachable."""
        if self.embeddings_reachable:
            semantic = self._semantic_search(query, limit=limit)
            if semantic is not None:
                return semantic
        items = self._keyword_search(query, limit=limit)
        return {
            "mode": "keyword",
            "note": "Keyword full-text search. Embeddings are off.",
            "items": items,
        }

    def _keyword_search(self, query: str, *, limit: int) -> list[dict[str, Any]]:
        match = _fts_query(query)
        with self._lock:
            if not match:
                rows = self._conn.execute(
                    f"SELECT {', '.join(_COLUMNS)} FROM items ORDER BY retrieved_at DESC LIMIT ?",
                    (max(1, limit),),
                ).fetchall()
                return [_row_dict(row) for row in rows]
            try:
                rows = self._conn.execute(
                    f"""
                    SELECT {', '.join('items.' + name for name in _COLUMNS)}
                    FROM items_fts
                    JOIN items ON items.rowid = items_fts.rowid
                    WHERE items_fts MATCH ?
                    ORDER BY items_fts.rank
                    LIMIT ?
                    """,
                    (match, max(1, limit)),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [_row_dict(row) for row in rows]

    def _semantic_search(self, query: str, *, limit: int) -> dict[str, Any] | None:
        try:
            query_vector = ollama_embed(query)
            rows = self.list(limit=200)
            scored: list[tuple[float, dict[str, Any]]] = []
            for row in rows:
                vector = ollama_embed(f"{row['title']}\n{row['body']}")
                scored.append((_cosine(query_vector, vector), row))
        except (OSError, urllib.error.URLError, ValueError, TypeError, json.JSONDecodeError) as exc:
            keyword = self._keyword_search(query, limit=limit)
            return {
                "mode": "keyword",
                "note": f"Embeddings unavailable ({exc}). Keyword search used.",
                "items": keyword,
            }
        scored.sort(key=lambda item: item[0], reverse=True)
        items = []
        for score, row in scored[: max(1, limit)]:
            copied = dict(row)
            copied["similarity"] = round(score, 4)
            items.append(copied)
        return {
            "mode": "semantic",
            "note": "Ranked with Ollama embeddings.",
            "items": items,
        }

    def _fetch(self, item_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_COLUMNS)} FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            return None
        return _row_dict(row)


def ollama_embed(text: str, timeout: float = 8.0) -> list[float]:
    """Call the local Ollama embeddings API. Raises on failure. Never invents a vector."""
    model = os.environ.get("GILVOR_EMBED_MODEL", "nomic-embed-text").strip() or "nomic-embed-text"
    payload = json.dumps({"model": model, "prompt": text}).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/embeddings",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    vector = data.get("embedding") if isinstance(data, dict) else None
    if not isinstance(vector, list) or not vector:
        raise OSError("Ollama returned no embedding")
    return [float(value) for value in vector]


def _row_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {name: row[name] for name in _COLUMNS}


def _fts_query(text: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", text or "")
    if not tokens:
        return ""
    return " AND ".join(f'"{token}"' for token in tokens[:12])


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        raise ValueError("embedding length mismatch")
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        raise ValueError("empty embedding magnitude")
    return dot / (left_norm * right_norm)
