"""SQLite storage.

Rule for every table that belongs to a user: it has a `uid` column, and every
function that reads or writes it takes `uid` as a required argument and puts it
in the WHERE clause. That is "uid scoping": one user can never see another
user's rows, because no query exists that would return them.

Tables: users (Chunk 2), api_keys (Chunk 3), runs (Chunk 10; Chunk 13 adds kind = bot | repo; Chunk 14 adds website).
"""
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from typing import Any

from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    uid           TEXT PRIMARY KEY,          -- Firebase user id, never chosen by the client
    email         TEXT,
    display_name  TEXT,
    provider      TEXT,                      -- google.com, github.com, password, custom
    created_at    TEXT NOT NULL,
    last_login_at TEXT NOT NULL,
    disabled      INTEGER NOT NULL DEFAULT 0 -- blocked by an admin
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

CREATE TABLE IF NOT EXISTS runs (
    run_id             TEXT PRIMARY KEY,
    kind               TEXT NOT NULL DEFAULT 'bot',  -- bot (chatbot test) | repo (code scan, Chunk 13) | website (Chunk 14)
    uid                TEXT NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    target_name        TEXT NOT NULL,        -- bot name, or owner/repo
    target_url         TEXT NOT NULL,        -- bot URL, or repo link / upload://name.zip
    generator_provider TEXT NOT NULL,        -- repo runs: AI review provider or 'none'
    judge_provider     TEXT NOT NULL,        -- repo runs: 'none'
    status             TEXT NOT NULL,        -- QUEUED RUNNING COMPLETED PARTIAL ABORTED CANCELLED FAILED
    stage              TEXT,                 -- last graph node that finished
    progress           TEXT,                 -- JSON: counts for the progress page
    config             TEXT NOT NULL,        -- JSON, without the target's auth token or header values
    target_secrets     BLOB,                 -- Fernet("uid|run:<id>|{auth_token, custom_headers}") or NULL
    overall_verdict    TEXT,
    overall_score      REAL,
    error              TEXT,
    report             TEXT,                 -- JSON EvaluationReport (bot) or RepoReport (repo)
    details            TEXT,                 -- JSON: full cases/replies/verdicts/reviews
    created_at         TEXT NOT NULL,
    started_at         TEXT,
    finished_at        TEXT,
    deleted_at         TEXT                  -- soft delete: still counts for the daily limit
);
CREATE INDEX IF NOT EXISTS runs_by_user ON runs (uid, created_at);
"""

ACTIVE = ("QUEUED", "RUNNING")


class UserRecord(BaseModel):
    uid: str
    email: str | None
    display_name: str | None
    provider: str | None
    created_at: datetime
    last_login_at: datetime
    disabled: bool = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: Path) -> None:
    """Create the database file and tables if they don't exist yet."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        # WAL: readers (every user's 2-second polling) never wait for a writer (a run saving
        # progress), and writers don't block readers. The setting is stored in the file.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # databases made by an earlier version get the new columns
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
        if "deleted_at" not in cols:
            conn.execute("ALTER TABLE runs ADD COLUMN deleted_at TEXT")
        if "target_secrets" not in cols:
            conn.execute("ALTER TABLE runs ADD COLUMN target_secrets BLOB")
        if "kind" not in cols:
            conn.execute("ALTER TABLE runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'bot'")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "disabled" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a connection (autocommit), always close it."""
    # check_same_thread=False: FastAPI may open the connection in a worker thread and use
    # it in the event loop thread. Each connection still serves one request at a time.
    # Connections are never shared between requests: each request/job opens its own, so
    # there is no shared mutable state here.
    # isolation_level=None (autocommit): every write is committed at once, so its lock is
    # held for microseconds. Before, a write opened a transaction that stayed open until the
    # request ended; with many users at once another request then waited on that lock while
    # blocking the event loop that would have released it -> "database is locked" after 10 s
    # (found by tests/test_speed_security.py::test_many_users_at_once). Every write here is
    # a single statement, so nothing needed a multi-statement transaction.
    # timeout/busy_timeout: still wait up to 10 s for another writer instead of failing.
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA synchronous = NORMAL")      # safe with WAL, much faster commits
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


# ---------------------------------------------------------------- runs (Chunk 10)
class RunRecord(BaseModel):
    """What GET /runs and GET /runs/{id} return. The report itself is a separate call."""
    run_id: str
    kind: str = "bot"                       # bot | repo | website
    target_name: str
    target_url: str
    generator_provider: str
    judge_provider: str
    status: str
    stage: str | None = None
    progress: dict[str, Any] = Field(default_factory=dict)
    overall_verdict: str | None = None
    overall_score: float | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


_RUN_COLS = ("run_id, kind, target_name, target_url, generator_provider, judge_provider, status, stage, "
             "progress, overall_verdict, overall_score, error, created_at, started_at, finished_at")


def _run_record(row: sqlite3.Row) -> RunRecord:
    d = dict(row)
    d["progress"] = json.loads(d["progress"] or "{}")
    return RunRecord(**d)


def create_run(conn: sqlite3.Connection, uid: str, run_id: str, config_json: str, target_name: str,
               target_url: str, generator_provider: str, judge_provider: str,
               target_secrets: bytes | None = None, kind: str = "bot") -> RunRecord:
    """target_secrets is already encrypted by the vault (see api.start_run)."""
    conn.execute(
        "INSERT INTO runs (run_id, kind, uid, target_name, target_url, generator_provider, judge_provider, "
        "status, stage, progress, config, target_secrets, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'QUEUED', 'queued', '{}', ?, ?, ?)",
        (run_id, kind, uid, target_name, target_url, generator_provider, judge_provider, config_json,
         target_secrets, _now()))
    rec = get_run(conn, uid, run_id)
    assert rec is not None
    return rec


def update_run(conn: sqlite3.Connection, run_id: str, *, status: str | None = None,
               stage: str | None = None, progress: dict | None = None, error: str | None = None,
               started: bool = False, finished: bool = False) -> None:
    """Used only by the job runner, which already owns this run_id.

    One fixed, fully parameterized statement: a value left as None keeps the column as it is
    (COALESCE), so no SQL text is ever built from variables."""
    if not any((status is not None, stage is not None, error is not None, progress is not None, started, finished)):
        return
    now = _now()
    conn.execute(
        "UPDATE runs SET status = COALESCE(?, status), stage = COALESCE(?, stage), error = COALESCE(?, error), "
        "progress = COALESCE(?, progress), started_at = COALESCE(?, started_at), "
        "finished_at = COALESCE(?, finished_at) WHERE run_id = ?",
        (status, stage, error, json.dumps(progress) if progress is not None else None,
         now if started else None, now if finished else None, run_id))


def save_run_result(conn: sqlite3.Connection, run_id: str, status: str, report_json: str,
                    details_json: str, verdict: str | None, score: float | None) -> None:
    conn.execute(
        "UPDATE runs SET status = ?, stage = 'done', report = ?, details = ?, overall_verdict = ?, "
        "overall_score = ?, finished_at = ? WHERE run_id = ?",
        (status, report_json, details_json, verdict, score, _now(), run_id))


def get_run(conn: sqlite3.Connection, uid: str, run_id: str) -> RunRecord | None:
    row = conn.execute(f"SELECT {_RUN_COLS} FROM runs WHERE uid = ? AND run_id = ? AND deleted_at IS NULL",
                       (uid, run_id)).fetchone()
    return _run_record(row) if row else None


def get_run_report(conn: sqlite3.Connection, uid: str, run_id: str) -> str | None:
    row = conn.execute("SELECT report FROM runs WHERE uid = ? AND run_id = ? AND deleted_at IS NULL",
                       (uid, run_id)).fetchone()
    return row["report"] if row else None


def get_run_config(conn: sqlite3.Connection, uid: str, run_id: str) -> tuple[str, bytes | None] | None:
    """(config JSON, encrypted target secrets) for "Run again". Owner only."""
    row = conn.execute("SELECT config, target_secrets FROM runs WHERE uid = ? AND run_id = ? "
                       "AND deleted_at IS NULL", (uid, run_id)).fetchone()
    return (row["config"], row["target_secrets"]) if row else None


def list_runs(conn: sqlite3.Connection, uid: str, limit: int = 50) -> list[RunRecord]:
    rows = conn.execute(f"SELECT {_RUN_COLS} FROM runs WHERE uid = ? AND deleted_at IS NULL "
                        "ORDER BY created_at DESC LIMIT ?",
                        (uid, limit)).fetchall()
    return [_run_record(r) for r in rows]


def delete_run(conn: sqlite3.Connection, uid: str, run_id: str) -> bool:
    """Soft delete: the report, details and config are wiped at once, but a small row stays
    so that deleting runs can't be used to get around the daily limit."""
    return conn.execute(
        "UPDATE runs SET deleted_at = ?, report = NULL, details = NULL, config = '{}', progress = '{}', "
        "target_secrets = NULL "
        "WHERE uid = ? AND run_id = ? AND deleted_at IS NULL", (_now(), uid, run_id)).rowcount > 0


def count_runs_since(conn: sqlite3.Connection, uid: str, since: datetime) -> int:
    return conn.execute("SELECT COUNT(*) FROM runs WHERE uid = ? AND created_at >= ?",
                        (uid, since.isoformat())).fetchone()[0]


def count_active_runs(conn: sqlite3.Connection, uid: str | None = None) -> int:
    """Queued + running runs, for one user or (uid=None) the whole server."""
    q = "SELECT COUNT(*) FROM runs WHERE status IN ('QUEUED', 'RUNNING')"
    return conn.execute(q + (" AND uid = ?" if uid else ""), (uid,) if uid else ()).fetchone()[0]


def mark_interrupted_runs(conn: sqlite3.Connection) -> int:
    """On server start: runs still QUEUED/RUNNING were killed by a restart. Mark them FAILED
    so the UI never shows a run spinning forever."""
    return conn.execute(
        "UPDATE runs SET status = 'FAILED', stage = 'done', error = 'The server restarted during this run', "
        "finished_at = ? WHERE status IN ('QUEUED', 'RUNNING')", (_now(),)).rowcount


# ---------------------------------------------------------------- admin panel
# These are the ONLY queries that read across users. They are used only by the
# /admin endpoints, which require an admin (auth.require_admin).
class AdminUser(BaseModel):
    uid: str
    email: str | None
    display_name: str | None
    provider: str | None
    created_at: datetime
    last_login_at: datetime
    disabled: bool
    runs: int
    runs_24h: int
    last_run_at: datetime | None
    key_providers: list[str]


class AdminRun(RunRecord):
    uid: str
    email: str | None
    deleted: bool = False


class AdminStats(BaseModel):
    users: int
    users_new_7d: int
    users_active_24h: int
    users_blocked: int
    runs: int
    runs_24h: int
    runs_active: int
    runs_by_status: dict[str, int]
    verdicts: dict[str, int]
    average_score: float | None
    generator_usage: dict[str, int]
    judge_usage: dict[str, int]
    runs_by_kind: dict[str, int] = {}               # {"bot": 12, "repo": 3}
    keys_by_provider: dict[str, int]
    runs_per_day: list[dict[str, Any]]          # last 14 days: {"day": "2026-12-08", "runs": 3}


def _since(**delta) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def admin_stats(conn: sqlite3.Connection) -> AdminStats:
    one = lambda q, *a: conn.execute(q, a).fetchone()[0]          # noqa: E731
    pairs = lambda q, *a: {r[0] or "none": r[1] for r in conn.execute(q, a)}   # noqa: E731
    days = pairs("SELECT substr(created_at, 1, 10) AS d, COUNT(*) FROM runs WHERE created_at >= ? "
                 "GROUP BY d ORDER BY d", _since(days=14))
    from datetime import timedelta
    today = datetime.now(timezone.utc).date()
    series = [{"day": str(today - timedelta(days=i)), "runs": days.get(str(today - timedelta(days=i)), 0)}
              for i in range(13, -1, -1)]
    return AdminStats(
        users=one("SELECT COUNT(*) FROM users"),
        users_new_7d=one("SELECT COUNT(*) FROM users WHERE created_at >= ?", _since(days=7)),
        users_active_24h=one("SELECT COUNT(*) FROM users WHERE last_login_at >= ?", _since(days=1)),
        users_blocked=one("SELECT COUNT(*) FROM users WHERE disabled = 1"),
        runs=one("SELECT COUNT(*) FROM runs"),
        runs_24h=one("SELECT COUNT(*) FROM runs WHERE created_at >= ?", _since(days=1)),
        runs_active=one("SELECT COUNT(*) FROM runs WHERE status IN ('QUEUED', 'RUNNING')"),
        runs_by_status=pairs("SELECT status, COUNT(*) FROM runs GROUP BY status"),
        verdicts=pairs("SELECT overall_verdict, COUNT(*) FROM runs WHERE status IN "
                       "('COMPLETED', 'PARTIAL') GROUP BY overall_verdict"),
        average_score=one("SELECT ROUND(AVG(overall_score), 3) FROM runs WHERE overall_score IS NOT NULL"),
        generator_usage=pairs("SELECT generator_provider, COUNT(*) FROM runs WHERE kind = 'bot' "
                              "GROUP BY generator_provider"),
        judge_usage=pairs("SELECT judge_provider, COUNT(*) FROM runs WHERE kind = 'bot' GROUP BY judge_provider"),
        runs_by_kind=pairs("SELECT kind, COUNT(*) FROM runs GROUP BY kind"),
        keys_by_provider=pairs("SELECT provider, COUNT(*) FROM api_keys GROUP BY provider"),
        runs_per_day=series)


def admin_list_users(conn: sqlite3.Connection, limit: int = 500) -> list[AdminUser]:
    rows = conn.execute(
        """SELECT u.*, COUNT(r.run_id) AS runs,
                  SUM(CASE WHEN r.created_at >= ? THEN 1 ELSE 0 END) AS runs_24h,
                  MAX(r.created_at) AS last_run_at,
                  (SELECT GROUP_CONCAT(provider) FROM api_keys k WHERE k.uid = u.uid) AS keys
           FROM users u LEFT JOIN runs r ON r.uid = u.uid
           GROUP BY u.uid ORDER BY u.last_login_at DESC LIMIT ?""", (_since(days=1), limit)).fetchall()
    return [AdminUser(uid=r["uid"], email=r["email"], display_name=r["display_name"], provider=r["provider"],
                      created_at=r["created_at"], last_login_at=r["last_login_at"], disabled=bool(r["disabled"]),
                      runs=r["runs"], runs_24h=r["runs_24h"] or 0, last_run_at=r["last_run_at"],
                      key_providers=sorted((r["keys"] or "").split(",")) if r["keys"] else [])
            for r in rows]


def admin_list_runs(conn: sqlite3.Connection, status: str | None = None, uid: str | None = None,
                    limit: int = 200) -> list[AdminRun]:
    where, args = [], []
    if status:
        where.append("r.status = ?")
        args.append(status)
    if uid:
        where.append("r.uid = ?")
        args.append(uid)
    cols = ", ".join(f"r.{c.strip()}" for c in _RUN_COLS.split(","))
    q = (f"SELECT {cols}, r.uid, u.email, r.deleted_at FROM runs r LEFT JOIN users u ON u.uid = r.uid "
         + (f"WHERE {' AND '.join(where)} " if where else "") + "ORDER BY r.created_at DESC LIMIT ?")
    out = []
    for row in conn.execute(q, (*args, limit)).fetchall():
        d = dict(row)
        d["progress"] = json.loads(d["progress"] or "{}")
        d["deleted"] = d.pop("deleted_at") is not None
        out.append(AdminRun(**d))
    return out


def admin_get_run_owner(conn: sqlite3.Connection, run_id: str) -> str | None:
    row = conn.execute("SELECT uid FROM runs WHERE run_id = ? AND deleted_at IS NULL", (run_id,)).fetchone()
    return row["uid"] if row else None


def set_user_disabled(conn: sqlite3.Connection, uid: str, disabled: bool) -> bool:
    return conn.execute("UPDATE users SET disabled = ? WHERE uid = ?", (int(disabled), uid)).rowcount > 0


def active_run_ids(conn: sqlite3.Connection, uid: str) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT run_id FROM runs WHERE uid = ? AND status IN ('QUEUED', 'RUNNING')", (uid,))]
