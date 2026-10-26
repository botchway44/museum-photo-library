"""Settings, read from environment variables (never from files in git).

REVIEW_DATA_DIR        database + media root (default ./var/review_data, git-ignored)
REVIEW_ENV             dev | prod (default dev)
REVIEW_SECRET_KEY      required in prod (>= 32 chars); keys the session-token HMAC
REVIEW_INSECURE_COOKIES=1  dev only: drop the Secure cookie flag (plain http://localhost); refused in prod
REVIEW_ALLOWED_ORIGINS comma list of extra allowed Origin values (same-origin is always allowed)
REVIEW_MAX_PACKAGE_MB  upload limit for the package import route (default 600)
REVIEW_MEDIA_MAX_AGE_S browser cache lifetime for photos, seconds (default 3600; 0 = no-store)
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
    session_absolute_s: int = 12 * 3600
    session_idle_s: int = 2 * 3600
    json_limit_bytes: int = 64 * 1024
    max_package_bytes: int = 600 * 1024 * 1024
    media_max_age_s: int = 3600
    # login throttling: failures inside window_s; lockout grows 30 s * 2^(excess) up to max_lockout_s
    lockout_window_s: int = 15 * 60
    lockout_user_ip: int = 5
    lockout_ip: int = 20
    lockout_user: int = 20
    lockout_base_s: int = 30
    max_lockout_s: int = 15 * 60
    min_password_len: int = 12
    # argon2id cost (defaults are argon2-cffi's RFC 9106 low-memory profile); tests lower them
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536
    argon2_parallelism: int = 4
    clock: Callable[[], float] = field(default=time.time, repr=False)

    @property
    def prod(self) -> bool:
        return self.env == "prod"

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
        if not self.secret_key:
            self.secret_key = secrets.token_urlsafe(48)  # dev: ephemeral, sessions die with the process
        self.data_dir = Path(self.data_dir)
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
        if e.get("REVIEW_MEDIA_MAX_AGE_S"):
            s.media_max_age_s = max(0, int(e["REVIEW_MEDIA_MAX_AGE_S"]))
        for k, v in overrides.items():
            if v is not None:
                setattr(s, k, v)
        return s.validate()
