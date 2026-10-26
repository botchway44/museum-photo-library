"""Password hashing (argon2id), session tokens, CSRF, password policy, login throttling."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}\Z")
MAX_PASSWORD_LEN = 256
RESERVED_PREFIX = "deleted-"  # anonymised accounts are renamed deleted-<id>; nobody may be created with it


class HasherBusy(Exception):
    """Raised instead of queueing: too many hashes already running (503) or too many from one address (429)."""

    def __init__(self, status=503, retry_after=2):
        super().__init__("hasher busy")
        self.status = status
        self.retry_after = retry_after


class Hasher:
    """argon2id with bounded concurrency. Every argon2 run allocates `argon2_memory_kib`, so at most `argon2_concurrency`
    run at once in the whole process (a burst of wrong-password logins cannot exhaust the container's memory). Callers that
    cannot get a slot within `argon2_queue_timeout_s` get HasherBusy, not an unbounded queue."""

    def __init__(self, settings):
        self.ph = PasswordHasher(time_cost=settings.argon2_time_cost, memory_cost=settings.argon2_memory_kib,
                                 parallelism=settings.argon2_parallelism, type=Type.ID)
        self._slots = threading.BoundedSemaphore(max(1, int(settings.argon2_concurrency)))
        self._wait = float(settings.argon2_queue_timeout_s)
        self._hash_wait = 15.0  # admin / password-change hashing may wait longer than a login
        self._ip_cap = max(1, int(settings.login_ip_concurrency))
        self._ip_lock = threading.Lock()
        self._ip_busy = {}
        self._held = threading.local()
        # verified for unknown usernames so the response time does not reveal whether the account exists
        self._dummy = self.ph.hash(secrets.token_urlsafe(24))

    @contextmanager
    def slot(self, wait=None):
        """Hold one of the argon2 slots (re-entrant per thread, so verify()/hash() inside do not deadlock)."""
        if getattr(self._held, "on", False):
            yield
            return
        if not self._slots.acquire(timeout=self._wait if wait is None else wait):
            raise HasherBusy(503, max(1, int(self._wait)))
        self._held.on = True
        try:
            yield
        finally:
            self._held.on = False
            self._slots.release()

    @contextmanager
    def ip_slot(self, ip):
        """At most `login_ip_concurrency` simultaneous login evaluations per client address."""
        with self._ip_lock:
            n = self._ip_busy.get(ip, 0)
            if n >= self._ip_cap:
                raise HasherBusy(429, 1)
            self._ip_busy[ip] = n + 1
        try:
            yield
        finally:
            with self._ip_lock:
                n = self._ip_busy.get(ip, 1) - 1
                if n <= 0:
                    self._ip_busy.pop(ip, None)
                else:
                    self._ip_busy[ip] = n

    def hash(self, password: str) -> str:
        with self.slot(wait=max(self._wait, self._hash_wait)):
            return self.ph.hash(password)

    def verify(self, stored, password: str) -> bool:
        with self.slot():
            try:
                return bool(self.ph.verify(stored, password))
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False

    def verify_dummy(self, password: str):
        self.verify(self._dummy, password)

    def needs_rehash(self, stored) -> bool:
        try:
            return self.ph.check_needs_rehash(stored)
        except InvalidHashError:
            return False


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


def token_hash(secret_key: str, token: str) -> str:
    """Keyed hash of the opaque session token; only this is stored, so a database leak cannot be replayed."""
    return hmac.new(secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def safe_equal(a, b) -> bool:
    return hmac.compare_digest(str(a or "").encode(), str(b or "").encode())


def generate_password() -> str:
    return secrets.token_urlsafe(15)  # 20 chars


def normalize_username(u) -> str:
    return str(u or "").strip().lower()


# ---------------------------------------------------------------- password policy (offline, no network)

_FALLBACK_BLOCK = ("password", "123456", "qwerty", "letmein", "welcome", "admin", "iloveyou", "museum", "review")
ROOTS = ("password", "passwd", "museum", "review", "brickstore", "welcome", "letmein", "changeme", "ilove",
         "spring", "summer", "autumn", "winter",  # season + year / season + season patterns
         # local place and museum terms people build passwords from (surnames of the collection's families included)
         "kennebunk", "kennebunkport", "maine", "brick", "store", "lord", "thompson", "bourne", "titcomb", "dudley", "hackett", "warren")
_LEET = str.maketrans({"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_SEQUENCES = ("0123456789012345678901234567890", "abcdefghijklmnopqrstuvwxyz",
              "qwertyuiop", "asdfghjkl", "zxcvbnm", "azertyuiop", "qwertzuiop", "1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik9ol0p")
# keyboard COLUMN walks (qaz wsx edc rfv tgb yhn ujm ik, ol. p) in both directions, also with the digit row interleaved
_SEQUENCES = _SEQUENCES + ("qazwsxedcrfvtgbyhnujmikolp", "zaqxswcdevfrbgtnhymjukilop", "zaq12wsxcde34rfvbgt56yhnmju78ik90olp",
                           "1qazxsw23edcvfr45tgbnhy67ujmik89olp0", "1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik9ol0p")
_SEQUENCES = _SEQUENCES + tuple(x[::-1] for x in _SEQUENCES)


@lru_cache(maxsize=1)
def common_passwords():
    path = Path(__file__).resolve().parent / "data" / "common_passwords.txt"
    try:
        words = {w.lower() for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#") for w in line.split()}
    except OSError:
        words = set()
    return frozenset(words | set(_FALLBACK_BLOCK))


def _strip_ends(s):
    return re.sub(r"^[\W\d_]+|[\W\d_]+$", "", s)


def _coverage(low):
    """Fraction of the password made of runs (>= 4) of one repeated character, a keyboard row or an alphabet/digit sequence."""
    n, i, covered = len(low), 0, 0
    while i < n:
        best = 1
        j = i + 1
        while j < n and low[j] == low[i]:
            j += 1
        best = max(best, j - i)
        for seq in _SEQUENCES:
            k = seq.find(low[i])
            while k != -1:
                m = 0
                while i + m < n and k + m < len(seq) and seq[k + m] == low[i + m]:
                    m += 1
                best = max(best, m)
                k = seq.find(low[i], k + 1)
        if best >= 4:
            covered += best
            i += best
        else:
            i += 1
    return covered / n if n else 0.0


def _periodic(low):
    n = len(low)
    return any(all(low[i] == low[i + p] for i in range(n - p)) for p in range(1, n // 2 + 1))


def _has_border(v, min_len=4):
    """True if a long prefix of v is repeated at its end (abcabc, abc123abc12, jordan23jordan): a block used twice."""
    n = len(v)
    return n >= 8 and any(v[:m] == v[-m:] for m in range(max(min_len, -(-n // 3)), n))


def _near_repeat(low):
    """A short block repeated (also with a one-character head or tail, or a trailing partial block): abc123abc123x, Admin1admin1x."""
    for base in (low, re.sub(r"[^a-z0-9]", "", low)):
        for v in (base, base[:-1], base[1:], base[1:-1]):
            if _has_border(v):
                return True
    return False


def _common_words():
    return frozenset(w for w in common_passwords() if w.isalpha() and len(w) >= 4) | {"spring", "summer", "autumn", "winter"}


def _name_tokens(username, display_name):
    out = set()
    u = normalize_username(username)
    if len(u) >= 3:
        out.add(u)
    d = str(display_name or "").lower()
    for tok in re.split(r"[^a-z0-9]+", d):
        if len(tok) >= 3:
            out.add(tok)
    flat = re.sub(r"[^a-z0-9]", "", d)
    if len(flat) >= 4:
        out.add(flat)
    return out


def check_password_policy(password, username="", min_len=12, display_name=""):
    """Returns a user-facing error string or None. Offline rules: length, repetition, common-password list (also with
    trailing digits/symbols and simple leet-speak removed), sequences/keyboard rows, own name, 'museum'/'review'/'password'
    roots, and a single word followed by a year."""
    if not isinstance(password, str):
        return "Password must be text."
    if len(password) < min_len:
        return "Password must be at least %d characters." % min_len
    if len(password) > MAX_PASSWORD_LEN:
        return "Password must be at most %d characters." % MAX_PASSWORD_LEN
    if len(set(password)) < 5:
        return "Password is too repetitive."
    if "\x00" in password:
        return "Password contains invalid characters."
    low = password.lower()
    squashed = re.sub(r"[^a-z0-9]", "", low)
    for name in _name_tokens(username, display_name):
        if name in low or name in squashed:
            return "Password must not contain your username or your name."
    block = common_passwords()
    deleet = low.translate(_LEET)
    variants = {low, _strip_ends(low), _strip_ends(deleet), re.sub(r"[^a-z]", "", low), re.sub(r"[^a-z]", "", deleet), squashed}
    if any(v in block for v in variants if v):
        return "This password is on a list of very common passwords. Use a longer phrase of several unrelated words."
    if _periodic(low) or _coverage(low) >= 0.75:
        return "This password is a repeated pattern, a keyboard row or a sequence (such as 123456 or qwerty). Use a longer phrase of several unrelated words."
    if _near_repeat(low):
        return "This password repeats a short block (such as abc123abc123). Use a longer phrase of several unrelated words."
    words = re.findall(r"[a-z]+", low)
    if 1 <= len(words) <= 3 and all(w in _common_words() for w in words):
        return "This password is only common words with numbers or symbols (such as Spring2026Summer). Use a phrase of several unrelated words."
    for v in (re.sub(r"[^a-z]", "", low), re.sub(r"[^a-z]", "", deleet)):
        for root in ROOTS:
            if root in v and len(v) - len(root) < 8:
                return "This password is built on an easily guessed word (such as museum, review or password). Use a phrase of several unrelated words."
    if re.fullmatch(r"[a-z]{1,12}[\W_]*(?:19|20)\d\d[\W_]*|[\W_]*(?:19|20)\d\d[\W_]*[a-z]{1,12}", low):
        return "A single word followed by a year is easy to guess. Use a phrase of several unrelated words."
    return None


# ---------------------------------------------------------------- login throttling

class Locked(Exception):
    def __init__(self, wait):
        super().__init__("locked")
        self.wait = wait


def unknown_key(secret_key, typed):
    """Stand-in for a typed username that is not an account: people type passwords into that box, so it is never stored.
    Stable per typed value (so throttling still works) but not reversible: hash prefix + length."""
    h = hmac.new(secret_key.encode(), b"unknown-user:" + str(typed).encode(), hashlib.sha256).hexdigest()[:10]
    return "unknown:%s:%d" % (h, len(str(typed)))


def ip_hash(secret_key, ip):
    return "h:" + hmac.new(secret_key.encode(), b"ip:" + str(ip).encode(), hashlib.sha256).hexdigest()[:16]


def _fails(conn, where, params, since):
    row = conn.execute("SELECT COUNT(*) AS n, MAX(at) AS last FROM login_attempts WHERE ok=0 AND at>=? AND " + where, (since,) + params).fetchone()
    return row["n"], row["last"]


def known_ip(conn, s, username, ip, now) -> bool:
    """True if this address logged in successfully as this user within trusted_ip_days (stored as a keyed hash)."""
    if not ip or s.trusted_ip_days <= 0:
        return False
    return conn.execute("SELECT 1 FROM login_attempts WHERE ok=1 AND username=? AND ip=? AND at>=? LIMIT 1",
                        (username, ip_hash(s.secret_key, ip), now - s.trusted_ip_days * 86400)).fetchone() is not None


def lockout_remaining(conn, s, username, ip, now) -> int:
    """Seconds the caller must wait (0 = allowed). Three scopes: username+ip, ip alone (password spraying),
    username alone from anywhere (distributed guessing; higher threshold). The username-wide scope does not apply to an
    address that already logged in as this user within trusted_ip_days, so strangers cannot lock the real user out of
    the place they normally sign in from."""
    since = now - s.lockout_window_s
    wait = 0.0
    last_ok = conn.execute("SELECT MAX(at) AS t FROM login_attempts WHERE ok=1 AND username=?", (username,)).fetchone()["t"] or 0
    trusted = known_ip(conn, s, username, ip, now)
    for where, params, thr, floor, skip in (("username=? AND ip=?", (username, ip), s.lockout_user_ip, max(since, last_ok), False),
                                            ("ip=?", (ip,), s.lockout_ip, since, False),
                                            ("username=?", (username,), s.lockout_user, max(since, last_ok), trusted)):
        if skip:
            continue
        n, last = _fails(conn, where, params, floor)
        if n >= thr and last is not None:
            dur = min(s.max_lockout_s, s.lockout_base_s * (2 ** min(n - thr, 16)))
            wait = max(wait, last + dur - now)
    return int(wait) + 1 if wait > 0 else 0


def begin_attempt(conn, s, username, ip, now) -> int:
    """Atomically check the lockout and record the attempt as a failure BEFORE the password is verified (a concurrent
    burst therefore sees every earlier guess). finish_attempt() flips it to success. Raises Locked(wait)."""
    from review_server import db  # local: db has no dependency on this module, keep import order simple
    with db.tx(conn):
        wait = lockout_remaining(conn, s, username, ip, now)
        if wait:
            raise Locked(wait)
        cur = conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES (?,?,?,0)", (username[:64], ip[:64], now))
        if secrets.randbelow(50) == 0:
            prune_attempts(conn, s, now)
        return cur.lastrowid


def finish_attempt(conn, s, attempt_id, ip, ok):
    if ok:
        conn.execute("UPDATE login_attempts SET ok=1, ip=? WHERE id=?", (ip_hash(s.secret_key, ip), attempt_id))


def prune_attempts(conn, s, now):
    conn.execute("DELETE FROM login_attempts WHERE ok=0 AND at<?", (now - max(24 * 3600, s.lockout_window_s * 2),))
    conn.execute("DELETE FROM login_attempts WHERE ok=1 AND at<?", (now - max(1, s.trusted_ip_days) * 86400,))


def record_attempt(conn, username, ip, ok, now):
    """Kept for callers that already know the outcome (no verification in flight)."""
    conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES (?,?,?,?)", (username[:64], ip[:64], now, int(ok)))


class AuditLimiter:
    """In-memory (single process) cap on audit rows an anonymous caller can cause: at most `limit` per key per window."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen = {}

    def allow(self, key, now, limit, window):
        with self._lock:
            start, n = self._seen.get(key, (now, 0))
            if now - start >= window:
                start, n = now, 0
            if n >= limit:
                self._seen[key] = (start, n)
                return False
            self._seen[key] = (start, n + 1)
            if len(self._seen) > 20000:
                self._seen = {k: v for k, v in self._seen.items() if now - v[0] < window}
            return True


def audit_limiter(app_state) -> AuditLimiter:
    lim = getattr(app_state, "audit_limiter", None)
    if lim is None:
        lim = app_state.audit_limiter = AuditLimiter()
    return lim


class WriteLimiter:
    """Per-user cap on state-changing requests (single process, in memory). It keeps the append-only logs (decision_log,
    annotation_log) from growing without bound when one signed-in account misbehaves: at most `per_min` requests in any 60 s,
    `per_hour` in any hour, and `bytes_per_hour` of declared request body in any hour. A refused request is not counted.
    hit() returns 0 when allowed, else the number of seconds to wait."""

    def __init__(self, per_min, per_hour, bytes_per_hour):
        self.per_min, self.per_hour, self.bytes_per_hour = per_min, per_hour, bytes_per_hour
        self._lock = threading.Lock()
        self._q = {}

    def hit(self, key, now, cost=0) -> int:
        with self._lock:
            q = self._q.setdefault(key, deque())
            while q and now - q[0][0] >= 3600:
                q.popleft()
            n_min = sum(1 for t, _ in reversed(q) if now - t < 60)
            if n_min >= self.per_min:
                first = [t for t, _ in q if now - t < 60][0]
                return max(1, int(first + 60 - now) + 1)
            if len(q) >= self.per_hour or sum(c for _, c in q) + cost > self.bytes_per_hour:
                return max(1, int(q[0][0] + 3600 - now) + 1) if q else 1
            q.append((now, cost))
            if len(self._q) > 5000:
                self._q = {k: v for k, v in self._q.items() if v and now - v[-1][0] < 3600}
            return 0


def write_limiter(app_state) -> WriteLimiter:
    lim = getattr(app_state, "write_limiter", None)
    if lim is None:
        s = app_state.settings
        lim = app_state.write_limiter = WriteLimiter(s.write_limit_per_min, s.write_limit_per_hour, s.write_bytes_per_hour)
    return lim
