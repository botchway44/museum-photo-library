"""python -m review_server <command>"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

from review_server import db, export, packages, photosearch, repo, retention, security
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
        first_admin = role == "admin" and conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0] == 0
        uid, used, generated = create_user_checked(conn, settings, hasher, args.username, args.display_name, role, pw, "cli", None)
        if not generated and not from_env and not first_admin:  # typed at a prompt: they chose it themselves. The FIRST admin always
            # has to change it at first login (the password has been typed on a server shell / may sit in shell history or a terminal log).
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
    p = sub.add_parser("purge", help="delete expired sessions and old login attempts / audit rows (never decisions)")
    p.add_argument("--audit-days", type=int, help="keep audit rows this many days (default: REVIEW_AUDIT_RETENTION_DAYS, 365)")
    p.add_argument("--sessions", action="store_true", help="also delete expired / idle sessions")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("delete-user", help="anonymise a user: decisions are kept, the name becomes deleted-<id>, sessions are removed")
    p.add_argument("username")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("argon2-bench", help="time one password verification with the configured argon2 settings (run on the real server)")
    p.add_argument("--runs", type=int, default=10)
    p = sub.add_parser("import-package")
    p.add_argument("source", help="package folder or zip from scripts/pipeline/build_review_package.py")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("export")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--package-id")
    p.add_argument("--excel-safe", action="store_true", help="Excel-safe variant (header `# excel_safe=1`, formula-looking cells quoted); merge_reviews.py reads it too")
    p = sub.add_parser("import-gallery", help="photo search: write the face gallery of the ACTIVE package (blind subset left out) from an embeddings array and its index CSV")
    p.add_argument("--embeddings", required=True, help="embeddings.npy (n x 512, unit length) written by scripts/pipeline/run_detection.py")
    p.add_argument("--index", required=True, help="embeddings_index.csv (embedding_index,face_id,image_id)")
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
            err = security.check_password_policy(pw, u["username"], settings.min_password_len, u["display_name"])
            if err:
                raise SystemExit("error: " + err)
            pw_hash = hasher.hash(pw)  # before the write transaction
            with db.tx(conn):
                repo.set_password(conn, u["id"], pw_hash, True)
                repo.revoke_sessions(conn, u["id"])
                repo.audit(conn, settings.clock, "cli", "password_reset", {"username": u["username"]})
        finally:
            conn.close()
        print("password reset for '%s'; all sessions revoked; change required at next login" % u["username"])
        if generated:
            print("new password (shown once): " + pw)
    elif args.cmd == "argon2-bench":
        import statistics
        h = security.Hasher(settings)
        stored = h.hash("benchmark-password-1")
        times = []
        for _ in range(max(1, args.runs)):
            t0 = time.perf_counter()
            h.verify(stored, "benchmark-password-2")
            times.append((time.perf_counter() - t0) * 1000)
        print("argon2id t=%d m=%d KiB p=%d: median %.0f ms, max %.0f ms over %d runs (target 100-300 ms on the production machine)"
              % (settings.argon2_time_cost, settings.argon2_memory_kib, settings.argon2_parallelism, statistics.median(times), max(times), len(times)))
    elif args.cmd == "purge":
        conn = _open(settings)
        try:
            counts = retention.purge(conn, settings, settings.clock(), args.audit_days, args.sessions, args.dry_run)
        except ValueError as e:
            raise SystemExit("error: %s" % e)
        finally:
            conn.close()
        print("%s: %s" % ("would delete" if args.dry_run else "deleted", ", ".join("%s=%d" % kv for kv in sorted(counts.items()))))
    elif args.cmd == "delete-user":
        if not args.yes:
            if not sys.stdin.isatty() or input("Type DELETE to anonymise '%s' (decisions are kept): " % args.username) != "DELETE":
                raise SystemExit("aborted (use --yes to skip the prompt)")
        conn = _open(settings)
        try:
            label = retention.anonymise_user(conn, settings, args.username)
        except ValueError as e:
            raise SystemExit("error: %s" % e)
        finally:
            conn.close()
        print("user anonymised as '%s'; sessions removed; decisions kept" % label)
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
        path = out / ("review-export-%s%s.csv" % (pid, "-excel-safe" if args.excel_safe else ""))
        path.write_text(export.to_csv(recs, safe=args.excel_safe), encoding="utf-8", newline="")
        os.chmod(path, 0o600)
        print("wrote %d rows to %s (merge with: scripts/analysis/merge_reviews.py --in-dir %s)" % (len(recs), path, out))
    elif args.cmd == "import-gallery":
        import csv
        from review_server.routes_explore import Index
        conn = _open(settings)
        try:
            pkg = repo.active_package(conn)
            if pkg is None:
                raise SystemExit("error: import a review package first")
            idx = Index(conn, pkg["package_id"])
            blind = set(idx.blind)
            with open(args.index, newline="", encoding="utf-8") as fh:
                rows = [(r["face_id"], r["image_id"]) for r in sorted(csv.DictReader(fh), key=lambda r: int(r["embedding_index"]))]
            try:
                meta = photosearch.build_gallery(settings.data_dir, pkg["package_id"], idx.face_image, blind, args.embeddings, rows, repo.iso(settings.clock()))
            except (ValueError, OSError, KeyError) as e:
                raise SystemExit("error: %s" % e)
            repo.audit(conn, settings.clock, "cli", "photo_gallery_import", {"faces": meta["n_faces"], "package_id": pkg["package_id"]})
        finally:
            conn.close()
        print("gallery for package %s: %d faces in %d photographs (%d blind-subset faces and %d faces outside the package left out)"
              % (meta["package_id"], meta["n_faces"], meta["n_images"], meta["dropped_blind_subset"], meta["dropped_not_in_package"]))
    elif args.cmd == "serve":
        import uvicorn
        from review_server.app import create_app
        uvicorn.run(create_app(settings), host=args.host, port=args.port, server_header=False, proxy_headers=True,
                    forwarded_allow_ips=os.environ.get("REVIEW_FORWARDED_ALLOW_IPS", "127.0.0.1"))
    return 0
