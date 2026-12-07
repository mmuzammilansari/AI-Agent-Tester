"""SQLite storage.

Rule for every table that belongs to a user: it has a `uid` column, and every
function that reads or writes it takes `uid` as a required argument and puts it
in the WHERE clause. That is "uid scoping": one user can never see another
user's rows, because no query exists that would return them.

Tables: users (Chunk 2), api_keys (Chunk 3). Runs come in Chunk 10.
"""
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    uid           TEXT PRIMARY KEY,          -- Firebase user id, never chosen by the client
    email         TEXT,
    display_name  TEXT,
    provider      TEXT,                      -- google.com, github.com, password, custom
    created_at    TEXT NOT NULL,
    last_login_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    uid         TEXT NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    provider    TEXT NOT NULL,               -- groq, gemini, openai, anthropic, nvidia
    ciphertext  BLOB NOT NULL,               -- Fernet("uid|provider|key"), never the plain key
    last4       TEXT NOT NULL,               -- only thing the UI ever shows
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (uid, provider)              -- one key per provider per user
);
"""


class UserRecord(BaseModel):
    uid: str
    email: str | None
    display_name: str | None
    provider: str | None
    created_at: datetime
    last_login_at: datetime


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: Path) -> None:
    """Create the database file and tables if they don't exist yet."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def upsert_user(conn: sqlite3.Connection, uid: str, email: str | None,
                display_name: str | None, provider: str | None) -> UserRecord:
    """Create the user on first login, refresh email/name/last login after that."""
    now = _now()
    conn.execute(
        """
        INSERT INTO users (uid, email, display_name, provider, created_at, last_login_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(uid) DO UPDATE SET
            email = excluded.email,
            display_name = excluded.display_name,
            provider = excluded.provider,
            last_login_at = excluded.last_login_at
        """,
        (uid, email, display_name, provider, now, now),
    )
    user = get_user(conn, uid)
    assert user is not None
    return user


def ensure_user(conn: sqlite3.Connection, uid: str, email: str | None = None) -> None:
    """Make sure a users row exists (other tables point at it). Changes nothing if it does."""
    now = _now()
    conn.execute(
        "INSERT OR IGNORE INTO users (uid, email, created_at, last_login_at) VALUES (?, ?, ?, ?)",
        (uid, email, now, now),
    )


def get_user(conn: sqlite3.Connection, uid: str) -> UserRecord | None:
    """Read one user. Only ever called with the uid from a verified token."""
    row = conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
    return UserRecord(**dict(row)) if row else None
