"""Settings, read from environment variables (never from files in git).

REVIEW_DATA_DIR        database + media root (default ./var/review_data, git-ignored)
REVIEW_ENV             dev | prod (default dev)
REVIEW_SECRET_KEY      required in prod (>= 32 chars); keys the session-token HMAC
REVIEW_INSECURE_COOKIES=1  dev only: drop the Secure cookie flag (plain http://localhost); refused in prod
REVIEW_ALLOWED_ORIGINS comma list of extra allowed Origin values (same-origin is always allowed)
REVIEW_MAX_PACKAGE_MB  upload limit for the package import route (default 600)
REVIEW_MAX_UNPACKED_MB total size a package may have once unpacked (default 1.5 x REVIEW_MAX_PACKAGE_MB)
REVIEW_WRITE_LIMIT_PER_MIN  per-user cap on answer-saving requests per minute (default 240; 4000 per hour)
REVIEW_MEDIA_MAX_AGE_S browser cache lifetime for photos, seconds (default 3600; 0 = no-store)
REVIEW_ARGON2_TIME_COST / REVIEW_ARGON2_MEMORY_KIB / REVIEW_ARGON2_PARALLELISM   argon2id cost (default 3 / 47104 / 1)
REVIEW_ARGON2_CONCURRENCY  argon2 runs allowed at once in the whole process (default 2; memory = this x memory_kib)
REVIEW_TRUSTED_IP_DAYS     an address that logged in as a user within this many days is not locked out by other people's guesses (30)
REVIEW_WEBAPP_DIR      folder with the built React front end (default <repo>/webapp/dist; served at /app/ only when it holds an index.html)
REVIEW_HELP_CONTACT    optional one line shown on the Help page as 'who to contact' (for example a name and an email address; default empty)
REVIEW_AUDIT_RETENTION_DAYS  `purge` deletes audit rows older than this (default 365)
REVIEW_PHOTO_SEARCH    1 = the 'Find similar faces from a photo' feature MAY be switched on (default off; museum approval first, see docs/PHOTO_SEARCH.md).
                       It still needs an administrator to switch it on (Admin page) and is a 404 for everybody until both are on
REVIEW_PHOTO_SEARCH_MAX_MB / _MAX_MP   largest upload (default 8 MB) and largest decoded picture (default 36 megapixels)
REVIEW_PHOTO_SEARCH_PER_HOUR           searches one person may start per hour (default 12; and 3 per minute)
REVIEW_PHOTO_SEARCH_MODEL_DIR          folder that holds models/buffalo_l/ (default <repo>/var/models; the same one the detection scripts use)
"""
from __future__ import annotations

import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    pass


@dataclass
class Settings:
    data_dir: Path = ROOT / "var" / "review_data"
    env: str = "dev"
    secret_key: str = ""
    insecure_cookies: bool = False
    allowed_origins: Tuple[str, ...] = ()
    static_dir: Path = Path(__file__).resolve().parent / "static"
    webapp_dir: Path = ROOT / "webapp" / "dist"   # built React front end (npm run build in webapp/), served at /app/ when index.html exists
    session_absolute_s: int = 12 * 3600
    session_idle_s: int = 2 * 3600
    json_limit_bytes: int = 64 * 1024
    max_package_bytes: int = 600 * 1024 * 1024
    max_unpacked_bytes: Optional[int] = None  # None: 1.5 x max_package_bytes
    write_limit_per_min: int = 240           # per user: PUT/POST/DELETE requests that write answers (decision-log growth)
    write_limit_per_hour: int = 4000
    write_bytes_per_hour: int = 48 * 1024 * 1024  # declared request-body bytes per user per hour (about 700 maximum-size saves)
    media_max_age_s: int = 3600
    # login throttling: failures inside window_s; lockout grows 30 s * 2^(excess) up to max_lockout_s
    lockout_window_s: int = 15 * 60
    lockout_user_ip: int = 5
    lockout_ip: int = 20
    lockout_user: int = 20
    lockout_base_s: int = 30
    max_lockout_s: int = 15 * 60
    min_password_len: int = 12
    # argon2id cost. Default: m=46 MiB (47104 KiB), t=3, p=1. OWASP's minimum equivalents are (m=46 MiB, t=1, p=1) or
    # (m=19 MiB, t=2, p=1); this is above both. p=1 because the target is a 1 vCPU VPS (extra lanes only add contention).
    # Memory per hash is m, and `argon2_concurrency` hashes may run at once, so peak argon2 memory is about 2 x 46 MiB.
    # Tests lower them.
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 47104
    argon2_parallelism: int = 1
    argon2_concurrency: int = 2
    argon2_queue_timeout_s: float = 2.0      # wait for an argon2 slot at most this long, then 503 + Retry-After
    login_ip_concurrency: int = 3            # simultaneous login evaluations per client address, then 429
    trusted_ip_days: int = 30
    audit_retention_days: int = 365
    audit_throttle_s: int = 300              # one login_locked audit row per account per this many seconds
    audit_fail_per_ip: int = 30              # login_failed audit rows one address can cause per audit_fail_window_s
    audit_fail_window_s: int = 600
    photo_search_env: bool = False           # REVIEW_PHOTO_SEARCH=1: the feature may be enabled (an admin must also switch it on)
    photo_search_max_bytes: int = 8 * 1024 * 1024
    photo_search_max_pixels: int = 36_000_000
    photo_search_per_min: int = 3
    photo_search_per_hour: int = 12
    photo_search_model_dir: Path = ROOT / "var" / "models"
    help_contact: str = ""                  # shown on the Help page (REVIEW_HELP_CONTACT); plain text, at most 200 characters
    clock: Callable[[], float] = field(default=time.time, repr=False)

    @property
    def prod(self) -> bool:
        return self.env == "prod"

    @property
    def unpacked_limit_bytes(self) -> int:
        return int(self.max_unpacked_bytes if self.max_unpacked_bytes is not None else self.max_package_bytes * 1.5)

    @property
    def secure_cookies(self) -> bool:
        return not self.insecure_cookies

    def validate(self) -> "Settings":
        if self.env not in ("dev", "prod"):
            raise ConfigError("REVIEW_ENV must be dev or prod")
        if self.prod and self.insecure_cookies:
            raise ConfigError("insecure cookies are not allowed in prod")
        if self.prod and len(self.secret_key) < 32:
            raise ConfigError("REVIEW_SECRET_KEY (>= 32 characters) is required in prod")
        if self.prod and (self.argon2_memory_kib < 19456 or self.argon2_time_cost < 2 or self.argon2_parallelism < 1):
            raise ConfigError("argon2 settings are below the OWASP minimum (m>=19 MiB, t>=2, p>=1)")
        if self.argon2_concurrency < 1 or self.login_ip_concurrency < 1:
            raise ConfigError("argon2_concurrency and login_ip_concurrency must be >= 1")
        if not self.secret_key:
            self.secret_key = secrets.token_urlsafe(48)  # dev: ephemeral, sessions die with the process
        self.data_dir = Path(self.data_dir)
        self.photo_search_model_dir = Path(self.photo_search_model_dir)
        self.webapp_dir = Path(self.webapp_dir)
        return self

    @classmethod
    def from_env(cls, env: Optional[dict] = None, **overrides) -> "Settings":
        e = os.environ if env is None else env
        s = cls()
        if e.get("REVIEW_DATA_DIR"):
            s.data_dir = Path(e["REVIEW_DATA_DIR"])
        s.env = (e.get("REVIEW_ENV") or "dev").strip().lower()
        s.secret_key = e.get("REVIEW_SECRET_KEY", "")
        s.insecure_cookies = e.get("REVIEW_INSECURE_COOKIES", "") == "1"
        s.allowed_origins = tuple(o.strip().rstrip("/") for o in (e.get("REVIEW_ALLOWED_ORIGINS") or "").split(",") if o.strip())
        if e.get("REVIEW_MAX_PACKAGE_MB"):
            s.max_package_bytes = int(float(e["REVIEW_MAX_PACKAGE_MB"]) * 1024 * 1024)
        if e.get("REVIEW_MAX_UNPACKED_MB"):
            s.max_unpacked_bytes = int(float(e["REVIEW_MAX_UNPACKED_MB"]) * 1024 * 1024)
        if e.get("REVIEW_WRITE_LIMIT_PER_MIN"):
            s.write_limit_per_min = int(e["REVIEW_WRITE_LIMIT_PER_MIN"])
        if e.get("REVIEW_MEDIA_MAX_AGE_S"):
            s.media_max_age_s = max(0, int(e["REVIEW_MEDIA_MAX_AGE_S"]))
        for env_name, attr, cast in (("REVIEW_ARGON2_TIME_COST", "argon2_time_cost", int), ("REVIEW_ARGON2_MEMORY_KIB", "argon2_memory_kib", int),
                                     ("REVIEW_ARGON2_PARALLELISM", "argon2_parallelism", int), ("REVIEW_ARGON2_CONCURRENCY", "argon2_concurrency", int),
                                     ("REVIEW_TRUSTED_IP_DAYS", "trusted_ip_days", int), ("REVIEW_AUDIT_RETENTION_DAYS", "audit_retention_days", int)):
            if e.get(env_name):
                setattr(s, attr, cast(e[env_name]))
        s.photo_search_env = e.get("REVIEW_PHOTO_SEARCH", "") == "1"
        if e.get("REVIEW_PHOTO_SEARCH_MAX_MB"):
            s.photo_search_max_bytes = max(1024, int(float(e["REVIEW_PHOTO_SEARCH_MAX_MB"]) * 1024 * 1024))
        if e.get("REVIEW_PHOTO_SEARCH_MAX_MP"):
            s.photo_search_max_pixels = max(10_000, int(float(e["REVIEW_PHOTO_SEARCH_MAX_MP"]) * 1_000_000))
        if e.get("REVIEW_PHOTO_SEARCH_PER_HOUR"):
            s.photo_search_per_hour = max(1, int(e["REVIEW_PHOTO_SEARCH_PER_HOUR"]))
        if e.get("REVIEW_PHOTO_SEARCH_MODEL_DIR"):
            s.photo_search_model_dir = Path(e["REVIEW_PHOTO_SEARCH_MODEL_DIR"])
        if e.get("REVIEW_WEBAPP_DIR"):
            s.webapp_dir = Path(e["REVIEW_WEBAPP_DIR"])
        if e.get("REVIEW_HELP_CONTACT"):
            s.help_contact = " ".join(e["REVIEW_HELP_CONTACT"].split())[:200]
        for k, v in overrides.items():
            if v is not None:
                setattr(s, k, v)
        return s.validate()
