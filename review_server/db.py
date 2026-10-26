"""SQLite access: schema, migrations (PRAGMA user_version), connection helper. All SQL elsewhere is parameterised."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = [
    # v1
    """
    CREATE TABLE users(
      id INTEGER PRIMARY KEY,
      username TEXT NOT NULL UNIQUE,
      display_name TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('reviewer','admin')),
      password_hash TEXT NOT NULL,
      must_change INTEGER NOT NULL DEFAULT 1,
      disabled INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      last_login_at TEXT
    );
    CREATE TABLE sessions(
      id INTEGER PRIMARY KEY,
      token_hash TEXT NOT NULL UNIQUE,
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      csrf TEXT NOT NULL,
      created_at REAL NOT NULL,
      last_seen_at REAL NOT NULL,
      expires_at REAL NOT NULL,
      ip TEXT,
      user_agent TEXT
    );
    CREATE INDEX sessions_user ON sessions(user_id);
    CREATE TABLE login_attempts(
      id INTEGER PRIMARY KEY,
      username TEXT NOT NULL,
      ip TEXT NOT NULL,
      at REAL NOT NULL,
      ok INTEGER NOT NULL
    );
    CREATE INDEX attempts_user_ip ON login_attempts(username, ip, at);
    CREATE INDEX attempts_ip ON login_attempts(ip, at);
    CREATE TABLE packages(
      id INTEGER PRIMARY KEY,
      package_id TEXT NOT NULL UNIQUE,
      imported_at TEXT NOT NULL,
      imported_by TEXT NOT NULL,
      item_counts_json TEXT NOT NULL,
      params_json TEXT NOT NULL DEFAULT '{}',
      built TEXT,
      seed INTEGER,
      active INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE items(
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      task TEXT NOT NULL,
      item_id TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      dbl INTEGER NOT NULL DEFAULT 0,
      search TEXT,
      PRIMARY KEY(package_id, task, item_id)
    );
    CREATE TABLE media(
      id INTEGER PRIMARY KEY,
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      kind TEXT NOT NULL CHECK(kind IN ('thumb','crop')),
      key TEXT NOT NULL,
      path TEXT NOT NULL,
      content_type TEXT NOT NULL,
      UNIQUE(package_id, kind, key)
    );
    CREATE TABLE decisions(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL REFERENCES packages(package_id),
      task TEXT NOT NULL,
      item_id TEXT NOT NULL,
      decision TEXT NOT NULL,
      note TEXT NOT NULL DEFAULT '',
      details_used INTEGER NOT NULL DEFAULT 0,
      face_id TEXT NOT NULL DEFAULT '',
      corrected_name TEXT NOT NULL DEFAULT '',
      client_ts TEXT NOT NULL DEFAULT '',
      updated_at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, task, item_id)
    );
    CREATE TABLE decision_log(
      id INTEGER PRIMARY KEY,
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL,
      task TEXT NOT NULL,
      item_id TEXT NOT NULL,
      decision TEXT NOT NULL,
      note TEXT NOT NULL DEFAULT '',
      details_used INTEGER NOT NULL DEFAULT 0,
      face_id TEXT NOT NULL DEFAULT '',
      corrected_name TEXT NOT NULL DEFAULT '',
      client_ts TEXT NOT NULL DEFAULT '',
      at TEXT NOT NULL,
      action TEXT NOT NULL CHECK(action IN ('set','undo'))
    );
    CREATE INDEX decision_log_user ON decision_log(user_id, package_id, task, item_id);
    CREATE TABLE details_seen(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL,
      task TEXT NOT NULL,
      item_id TEXT NOT NULL,
      at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, task, item_id)
    );
    CREATE TABLE comments(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL,
      image_id TEXT NOT NULL,
      comment TEXT NOT NULL DEFAULT '',
      flag INTEGER NOT NULL DEFAULT 0,
      flag_note TEXT NOT NULL DEFAULT '',
      flag_extra TEXT NOT NULL DEFAULT '',
      updated_at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, image_id)
    );
    CREATE TABLE audit_log(
      id INTEGER PRIMARY KEY,
      at TEXT NOT NULL,
      actor TEXT NOT NULL,
      action TEXT NOT NULL,
      detail_json TEXT NOT NULL DEFAULT '{}',
      ip TEXT
    );
    """,
]


def connect(path) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI runs the get_conn dependency and the route in different threadpool threads. Each connection
    # belongs to one request and is used by one step at a time, so moving it between threads is safe.
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None, check_same_thread=False)  # autocommit; explicit BEGIN in tx()
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def migrate(conn: sqlite3.Connection):
    cur = conn.execute("PRAGMA user_version").fetchone()[0]
    if cur > len(MIGRATIONS):
        raise RuntimeError("database is newer than this server (user_version %d)" % cur)
    for v in range(cur, len(MIGRATIONS)):
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in [s for s in MIGRATIONS[v].split(";\n") if s.strip()]:
                conn.execute(stmt)
            conn.execute("PRAGMA user_version=%d" % (v + 1))  # integer literal only
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def init_db(data_dir) -> Path:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "review.sqlite3"
    conn = connect(path)
    try:
        migrate(conn)
    finally:
        conn.close()
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


@contextmanager
def tx(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
