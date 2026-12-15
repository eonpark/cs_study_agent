"""SQLite schema and connections."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

_SCHEMA_V1 = """
CREATE TABLE topics (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  area TEXT NOT NULL,
  level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 3),
  description TEXT NOT NULL,
  ord INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE prerequisites (
  topic_id TEXT NOT NULL REFERENCES topics(id),
  prereq_id TEXT NOT NULL REFERENCES topics(id),
  PRIMARY KEY (topic_id, prereq_id)
);
CREATE TABLE lessons (
  id INTEGER PRIMARY KEY,
  topic_id TEXT NOT NULL REFERENCES topics(id),
  studied_at TEXT NOT NULL,
  summary TEXT NOT NULL,
  sources_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX lessons_topic ON lessons(topic_id, studied_at);
CREATE TABLE quizzes (
  id INTEGER PRIMARY KEY,
  lesson_id INTEGER NOT NULL REFERENCES lessons(id),
  items_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE quiz_attempts (
  id INTEGER PRIMARY KEY,
  quiz_id INTEGER NOT NULL REFERENCES quizzes(id),
  answered_at TEXT NOT NULL,
  correct INTEGER NOT NULL,
  total INTEGER NOT NULL,
  answers_json TEXT NOT NULL,
  is_first INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX quiz_first_attempt ON quiz_attempts(quiz_id) WHERE is_first = 1;
CREATE TABLE reviews (
  topic_id TEXT PRIMARY KEY REFERENCES topics(id),
  last_reviewed_at TEXT NOT NULL,
  interval_days INTEGER NOT NULL,
  due_at TEXT NOT NULL,
  step INTEGER NOT NULL,
  last_score REAL
);
CREATE TABLE tool_calls (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  client TEXT,
  tool TEXT NOT NULL,
  args_json TEXT NOT NULL,
  ok INTEGER NOT NULL,
  error TEXT,
  latency_ms REAL NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection in autocommit mode; use `transaction` for writes."""
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def reading(path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(path: str | Path) -> Iterator[sqlite3.Connection]:
    """One write transaction: commit on success, roll back on any error."""
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def init_db(path: str | Path) -> None:
    """Create the schema on first start; refuse a database from a newer version."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with reading(path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"database schema v{version} is newer than this server (v{SCHEMA_VERSION})")
        if version == 0:
            conn.executescript(f"BEGIN;{_SCHEMA_V1}PRAGMA user_version = {SCHEMA_VERSION};COMMIT;")
