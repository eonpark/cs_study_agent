import sqlite3

import pytest

from study_mcp import db


def test_init_is_idempotent_and_uses_wal(tmp_path):
    path = tmp_path / "sub" / "study.db"
    db.init_db(path)
    db.init_db(path)
    with db.reading(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_newer_schema_is_refused(tmp_path):
    path = tmp_path / "study.db"
    db.init_db(path)
    with db.reading(path) as conn:
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        db.init_db(path)


def test_transaction_rolls_back_and_foreign_keys_hold(tmp_path):
    path = tmp_path / "study.db"
    db.init_db(path)
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(path) as conn:
            conn.execute("INSERT INTO topics VALUES ('os.a', 'A', 'os', 1, 'd', 0, 1)")
            conn.execute("INSERT INTO prerequisites VALUES ('os.a', 'os.missing')")
    with db.reading(path) as conn:
        assert conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 0
