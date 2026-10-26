"""python -m review_server <command>"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from review_server import db, export, packages, repo, security
from review_server.config import ConfigError, Settings
from review_server.errors import ApiError
from review_server.routes_admin import create_user_checked


def _password(env_name, confirm=True):
    """(password, from_env). Never echoed; read from the environment variable or prompted twice."""
    pw = os.environ.get(env_name)
    if pw:
        return pw, True
    if not sys.stdin.isatty():
        raise SystemExit("no password: set %s or run in a terminal" % env_name)
    pw = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Repeat password: ") != pw:
        raise SystemExit("passwords differ")
    return pw, False


def _open(settings):
    db.init_db(settings.data_dir)
    return db.connect(Path(settings.data_dir) / "review.sqlite3")


def _make_user(settings, args, role, env_name, generate=False):
    conn = _open(settings)
    hasher = security.Hasher(settings)
    pw, from_env = (None, False) if generate else _password(env_name)
    try:
        with db.tx(conn):
            uid, used, generated = create_user_checked(conn, settings, hasher, args.username, args.display_name, role, pw, "cli", None)
        if not generated and not from_env:  # typed by the operator at a prompt: they chose it themselves
            conn.execute("UPDATE users SET must_change=0 WHERE id=?", (uid,))
    except ApiError as e:
        raise SystemExit("error: " + e.message)
    finally:
        conn.close()
    print("created %s '%s'" % (role, security.normalize_username(args.username)))
    if generated:
        print("initial password (shown once, change required at first login): " + used)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m review_server")
    ap.add_argument("--data-dir", help="overrides REVIEW_DATA_DIR")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin", help="password from REVIEW_ADMIN_PASSWORD or a prompt (never echoed)")
    p.add_argument("username")
    p.add_argument("--display-name", default="")
    p = sub.add_parser("create-user", help="password from REVIEW_USER_PASSWORD, a prompt (--prompt) or generated and printed once")
    p.add_argument("username")
    p.add_argument("--display-name", default="")
    p.add_argument("--role", choices=["reviewer", "admin"], default="reviewer")
    p.add_argument("--prompt", action="store_true")
    p = sub.add_parser("reset-password", help="generates a new password (printed once) unless --prompt or REVIEW_USER_PASSWORD")
    p.add_argument("username")
    p.add_argument("--prompt", action="store_true")
    p = sub.add_parser("import-package")
    p.add_argument("source", help="package folder or zip from scripts/build_review_package.py")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("export")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--package-id")
    p = sub.add_parser("serve")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)
    try:
        settings = Settings.from_env(**({"data_dir": Path(args.data_dir)} if args.data_dir else {}))
    except ConfigError as e:
        raise SystemExit("config error: " + str(e))

    if args.cmd == "create-admin":
        _make_user(settings, args, "admin", "REVIEW_ADMIN_PASSWORD")
    elif args.cmd == "create-user":
        _make_user(settings, args, args.role, "REVIEW_USER_PASSWORD", generate=not args.prompt and not os.environ.get("REVIEW_USER_PASSWORD"))
    elif args.cmd == "reset-password":
        conn = _open(settings)
        hasher = security.Hasher(settings)
        try:
            u = repo.get_user_by_name(conn, security.normalize_username(args.username))
            if u is None:
                raise SystemExit("error: no such user")
            generated = not args.prompt and not os.environ.get("REVIEW_USER_PASSWORD")
            pw = security.generate_password() if generated else _password("REVIEW_USER_PASSWORD")[0]
            err = security.check_password_policy(pw, u["username"], settings.min_password_len)
            if err:
                raise SystemExit("error: " + err)
            with db.tx(conn):
                repo.set_password(conn, u["id"], hasher.hash(pw), True)
                repo.revoke_sessions(conn, u["id"])
                repo.audit(conn, settings.clock, "cli", "password_reset", {"username": u["username"]})
        finally:
            conn.close()
        print("password reset for '%s'; all sessions revoked; change required at next login" % u["username"])
        if generated:
            print("new password (shown once): " + pw)
    elif args.cmd == "import-package":
        db.init_db(settings.data_dir)
        try:
            r = packages.import_package(settings, args.source, "cli", args.force)
        except packages.PackageError as e:
            raise SystemExit("error: [%s] %s" % (e.code, e.message))
        print("imported package %s: %s" % (r["package_id"], r["counts"]))
    elif args.cmd == "export":
        conn = _open(settings)
        try:
            recs = export.export_records(conn, args.package_id)
            repo.audit(conn, settings.clock, "cli", "export", {"rows": len(recs)})
        finally:
            conn.close()
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        pid = recs[0]["package_id"] if recs else "empty"
        path = out / ("review-export-%s.csv" % pid)
        path.write_text(export.to_csv(recs), encoding="utf-8", newline="")
        os.chmod(path, 0o600)
        print("wrote %d rows to %s (merge with: scripts/merge_reviews.py --in-dir %s)" % (len(recs), path, out))
    elif args.cmd == "serve":
        import uvicorn
        from review_server.app import create_app
        uvicorn.run(create_app(settings), host=args.host, port=args.port, server_header=False, proxy_headers=True,
                    forwarded_allow_ips=os.environ.get("REVIEW_FORWARDED_ALLOW_IPS", "127.0.0.1"))
    return 0
