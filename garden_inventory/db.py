"""SQLite connection helper and idempotent migration runner.

Migrations are sequential `NNNN_*.sql` files in `migrations/`. A `schema_version`
table records which have been applied; `migrate()` runs only the unapplied ones.
Raw SQL, no ORM (project convention).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection with foreign keys on and Row access by column name.

    WAL mode + a busy timeout so the web app stays usable during an ingest:
    in WAL mode readers never block writers and writers never block readers,
    so a page can read the inventory while the worker writes; the busy
    timeout makes the rare write-write contention wait instead of failing
    immediately with `database is locked`.
    """
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def _applied_versions(conn: sqlite3.Connection) -> set[int]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    rows = conn.execute("SELECT version FROM schema_version").fetchall()
    return {r[0] for r in rows}


def migrate(db_path: str | Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply any unapplied migrations. Returns the versions applied this call.

    Idempotent: rerunning after all migrations are applied is a no-op.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    applied = _applied_versions(conn)

    files = sorted(migrations_dir.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    newly_applied: list[int] = []
    try:
        for f in files:
            version = int(f.name[:4])
            if version in applied:
                continue
            with conn:
                conn.executescript(f.read_text())
                conn.execute(
                    "INSERT INTO schema_version(version, applied_at) "
                    "VALUES (?, datetime('now'))",
                    (version,),
                )
            newly_applied.append(version)
    finally:
        conn.close()
    return newly_applied
