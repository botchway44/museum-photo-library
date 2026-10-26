"""Password hashing (argon2id), session tokens, CSRF, password policy, login throttling."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
MAX_PASSWORD_LEN = 256


class Hasher:
    def __init__(self, settings):
        self.ph = PasswordHasher(time_cost=settings.argon2_time_cost, memory_cost=settings.argon2_memory_kib,
                                 parallelism=settings.argon2_parallelism, type=Type.ID)
        # verified for unknown usernames so the response time does not reveal whether the account exists
        self._dummy = self.ph.hash(secrets.token_urlsafe(24))

    def hash(self, password: str) -> str:
        return self.ph.hash(password)

    def verify(self, stored, password: str) -> bool:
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


def check_password_policy(password, username="", min_len=12):
    """Returns an error string or None."""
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
    u = normalize_username(username)
    if u and u in password.lower():
        return "Password must not contain the username."
    return None


# ---------------------------------------------------------------- login throttling

def _fails(conn, where, params, since):
    row = conn.execute("SELECT COUNT(*) AS n, MAX(at) AS last FROM login_attempts WHERE ok=0 AND at>=? AND " + where, (since,) + params).fetchone()
    return row["n"], row["last"]


def lockout_remaining(conn, s, username, ip, now) -> int:
    """Seconds the caller must wait (0 = allowed). Three scopes: username+ip, ip alone (password spraying),
    username alone from anywhere (distributed guessing; higher threshold so a stranger cannot cheaply lock a user out)."""
    since = now - s.lockout_window_s
    wait = 0.0
    last_ok = conn.execute("SELECT MAX(at) AS t FROM login_attempts WHERE ok=1 AND username=?", (username,)).fetchone()["t"] or 0
    for where, params, thr, floor in (("username=? AND ip=?", (username, ip), s.lockout_user_ip, max(since, last_ok)),
                                      ("ip=?", (ip,), s.lockout_ip, since),
                                      ("username=?", (username,), s.lockout_user, max(since, last_ok))):
        n, last = _fails(conn, where, params, floor)
        if n >= thr and last is not None:
            dur = min(s.max_lockout_s, s.lockout_base_s * (2 ** min(n - thr, 16)))
            wait = max(wait, last + dur - now)
    return int(wait) + 1 if wait > 0 else 0


def record_attempt(conn, username, ip, ok, now):
    conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES (?,?,?,?)", (username[:64], ip[:64], now, int(ok)))
    if secrets.randbelow(50) == 0:  # opportunistic pruning
        conn.execute("DELETE FROM login_attempts WHERE at<?", (now - 24 * 3600,))
