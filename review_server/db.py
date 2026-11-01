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
    # v2: face labelling (annotation) task. media.kind gains 'display' (table rebuilt: SQLite cannot alter a CHECK).
    """
    CREATE TABLE media_v2(
      id INTEGER PRIMARY KEY,
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      kind TEXT NOT NULL CHECK(kind IN ('thumb','crop','display')),
      key TEXT NOT NULL,
      path TEXT NOT NULL,
      content_type TEXT NOT NULL,
      UNIQUE(package_id, kind, key)
    );
    INSERT INTO media_v2(id, package_id, kind, key, path, content_type) SELECT id, package_id, kind, key, path, content_type FROM media;
    DROP TABLE media;
    ALTER TABLE media_v2 RENAME TO media;
    CREATE TABLE annotate_meta(
      package_id TEXT PRIMARY KEY REFERENCES packages(package_id) ON DELETE CASCADE,
      page_id TEXT NOT NULL,
      policy_text TEXT NOT NULL,
      policy_sha256 TEXT NOT NULL,
      policy_line TEXT NOT NULL,
      policy_html TEXT NOT NULL,
      detections_fingerprint TEXT NOT NULL,
      blind_fingerprint TEXT NOT NULL,
      names_json TEXT NOT NULL
    );
    CREATE TABLE annotate_images(
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      image_id TEXT NOT NULL,
      position INTEGER NOT NULL,
      blind INTEGER NOT NULL,
      meta_json TEXT NOT NULL,
      model_json TEXT NOT NULL,
      PRIMARY KEY(package_id, image_id)
    );
    CREATE TABLE annotations(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL REFERENCES packages(package_id),
      image_id TEXT NOT NULL,
      mode TEXT NOT NULL CHECK(mode IN ('blind','assisted')),
      image_decision TEXT NOT NULL DEFAULT '' CHECK(image_decision IN ('','done','skip')),
      skip_reason TEXT NOT NULL DEFAULT '',
      updated_at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, image_id, mode)
    );
    CREATE TABLE annotation_faces(
      user_id INTEGER NOT NULL,
      package_id TEXT NOT NULL,
      image_id TEXT NOT NULL,
      mode TEXT NOT NULL,
      idx INTEGER NOT NULL,
      face_id TEXT NOT NULL,
      source TEXT NOT NULL CHECK(source IN ('model','manual')),
      model_face_id TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL CHECK(status IN ('pending','accepted','rejected','unassessable')),
      x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,
      person_name TEXT NOT NULL DEFAULT '',
      certainty TEXT NOT NULL DEFAULT '',
      evidence TEXT NOT NULL DEFAULT '',
      edited INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY(user_id, package_id, image_id, mode, idx),
      FOREIGN KEY(user_id, package_id, image_id, mode) REFERENCES annotations(user_id, package_id, image_id, mode) ON DELETE CASCADE
    );
    CREATE TABLE annotate_unlocks(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL REFERENCES packages(package_id),
      image_id TEXT NOT NULL,
      at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, image_id)
    );
    CREATE TABLE annotation_log(
      id INTEGER PRIMARY KEY,
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL,
      image_id TEXT NOT NULL,
      mode TEXT NOT NULL,
      action TEXT NOT NULL CHECK(action IN ('save','unlock')),
      state_json TEXT NOT NULL,
      at TEXT NOT NULL
    );
    CREATE INDEX annotation_log_user ON annotation_log(user_id, package_id, image_id, mode);
    CREATE TRIGGER annotation_log_no_update BEFORE UPDATE ON annotation_log BEGIN SELECT RAISE(ABORT, 'annotation_log is append-only'); END;
    CREATE TRIGGER annotation_log_no_delete BEFORE DELETE ON annotation_log BEGIN SELECT RAISE(ABORT, 'annotation_log is append-only'); END;
    """,
    # v3: second annotate set ('groups'), 'looks like' suggestions and the per-face answers to them (task A5).
    # annotate_suggest.control is the server-side control flag (a deliberately weak top suggestion): never sent to reviewers.
    """
    ALTER TABLE annotate_images ADD COLUMN set_name TEXT NOT NULL DEFAULT 'pilot';
    ALTER TABLE annotate_meta ADD COLUMN groups_fingerprint TEXT NOT NULL DEFAULT '';
    ALTER TABLE annotate_meta ADD COLUMN suggest_json TEXT NOT NULL DEFAULT '';
    CREATE TABLE annotate_suggest(
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      image_id TEXT NOT NULL,
      face_id TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      control INTEGER NOT NULL DEFAULT 0,
      top_score REAL,
      PRIMARY KEY(package_id, face_id)
    );
    CREATE INDEX annotate_suggest_image ON annotate_suggest(package_id, image_id);
    CREATE TABLE annotation_suggest(
      user_id INTEGER NOT NULL REFERENCES users(id),
      package_id TEXT NOT NULL REFERENCES packages(package_id),
      image_id TEXT NOT NULL,
      face_id TEXT NOT NULL,
      shown_json TEXT NOT NULL,
      filename_key TEXT NOT NULL DEFAULT '',
      caption_name TEXT NOT NULL DEFAULT '',
      accepted_key TEXT NOT NULL DEFAULT '',
      accepted_source TEXT NOT NULL DEFAULT '' CHECK(accepted_source IN ('','looks_like','filename','caption')),
      typed_name TEXT NOT NULL DEFAULT '',
      action TEXT NOT NULL CHECK(action IN ('accepted','rejected_all','typed','skipped')),
      control INTEGER NOT NULL,
      top_score REAL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY(user_id, package_id, face_id)
    );
    CREATE INDEX annotation_suggest_image ON annotation_suggest(user_id, package_id, image_id);
    """,
    # v4: caption crops (task A6). media.kind gains 'caption' (table rebuilt again: SQLite cannot alter a CHECK) and the per-face answer log
    # records whether a caption crop was shown (caption_crop 0/1), how sure its link was and the text class of the caption.
    """
    CREATE TABLE media_v4(
      id INTEGER PRIMARY KEY,
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      kind TEXT NOT NULL CHECK(kind IN ('thumb','crop','display','caption')),
      key TEXT NOT NULL,
      path TEXT NOT NULL,
      content_type TEXT NOT NULL,
      UNIQUE(package_id, kind, key)
    );
    INSERT INTO media_v4(id, package_id, kind, key, path, content_type) SELECT id, package_id, kind, key, path, content_type FROM media;
    DROP TABLE media;
    ALTER TABLE media_v4 RENAME TO media;
    ALTER TABLE annotation_suggest ADD COLUMN caption_crop INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE annotation_suggest ADD COLUMN caption_link TEXT NOT NULL DEFAULT '';
    ALTER TABLE annotation_suggest ADD COLUMN caption_class TEXT NOT NULL DEFAULT '';
    """,
    # v5: small per-user preferences for the web app (whitelisted keys, see routes_home.PREF_KEYS): whether the first-visit tour was dismissed.
    """
    CREATE TABLE user_prefs(
      user_id INTEGER NOT NULL REFERENCES users(id),
      key TEXT NOT NULL,
      value TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY(user_id, key)
    );
    """,
    # v6: precomputed 'looks like' neighbours (Browse, Photo page, Graph): per face its most similar faces in OTHER photographs.
    # Ids and cosine only (no embeddings). The importer refuses a file that mentions a blind-subset image, so no row ever does.
    """
    CREATE TABLE neighbors(
      package_id TEXT NOT NULL REFERENCES packages(package_id) ON DELETE CASCADE,
      face_id TEXT NOT NULL,
      rank INTEGER NOT NULL,
      nb_face_id TEXT NOT NULL,
      image_id TEXT NOT NULL,
      nb_image_id TEXT NOT NULL,
      cos REAL NOT NULL,
      PRIMARY KEY(package_id, face_id, rank)
    );
    CREATE INDEX neighbors_image ON neighbors(package_id, image_id);
    CREATE INDEX neighbors_nb_image ON neighbors(package_id, nb_image_id);
    """,
    # v7: family / relationship links that reviewers enter (Family tree page). One row per reviewer and relationship: person names are the
    # normalised file-name names ("keys"), never inferred from faces. `canon` is the direction-free form (a child entry is stored as the
    # parent entry the other way round, spouse and sibling are sorted) so two reviewers who say the same thing agree on the same canon.
    # stance 'agree' = the reviewer states the relationship, 'disagree' = the reviewer says it is wrong. A link counts as confirmed only
    # when at least CONFIRM_MIN different reviewers agree and nobody disagrees (the same rule as 'Same person?' answers).
    """
    CREATE TABLE relationships(
      id INTEGER PRIMARY KEY,
      key_a TEXT NOT NULL,
      key_b TEXT NOT NULL,
      kind TEXT NOT NULL CHECK(kind IN ('parent','child','spouse','sibling')),
      canon TEXT NOT NULL,
      stance TEXT NOT NULL DEFAULT 'agree' CHECK(stance IN ('agree','disagree')),
      entered_by INTEGER NOT NULL REFERENCES users(id),
      source_note TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      UNIQUE(entered_by, canon)
    );
    CREATE INDEX relationships_canon ON relationships(canon);
    CREATE INDEX relationships_a ON relationships(key_a);
    CREATE INDEX relationships_b ON relationships(key_b);
    """,
    # v8: server-side switches an administrator can flip (key/value, whitelisted keys in repo.SETTING_KEYS). 'photo_search_enabled' is the on/off
    # toggle of the upload-a-photo face search; a missing row means off.
    """
    CREATE TABLE app_settings(
      key TEXT PRIMARY KEY,
      value TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      updated_by TEXT NOT NULL DEFAULT ''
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
