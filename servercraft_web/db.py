"""SQLite database setup with WAL mode."""

import sqlite3
from contextlib import contextmanager

from .config import get_db_path

SCHEMA = """\
CREATE TABLE IF NOT EXISTS servers (
    name TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    script TEXT NOT NULL DEFAULT 'neoforge',
    status TEXT NOT NULL DEFAULT 'stopped',
    ip_address TEXT,
    player_count INTEGER,
    max_players INTEGER DEFAULT 20,
    ddns_hostname TEXT,
    config_json TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_name TEXT NOT NULL REFERENCES servers(name),
    command TEXT NOT NULL,
    params_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    result_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP,
    completed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS job_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    message TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    """Create tables if they don't exist."""
    conn = _get_connection()
    conn.executescript(SCHEMA)
    conn.close()


@contextmanager
def get_db():
    """Yield a database connection, committing on success."""
    conn = _get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
