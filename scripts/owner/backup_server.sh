#!/usr/bin/env bash
# Consistent backup of the review server: SQLite online backup + media tar, timestamped, rotated.
# Usage: scripts/owner/backup_server.sh [--data-dir DIR] [--out-dir DIR] [--keep N]
# Env equivalents: REVIEW_DATA_DIR (default /data), BACKUP_DIR (default /backups), BACKUP_KEEP (default 14),
#   REVIEW_DB (default: the single *.sqlite3 / *.db file in DATA_DIR), REVIEW_MEDIA_DIR (default DATA_DIR/media).
# The database is copied with SQLite's online backup API (via python), never by copying a live file.
# Output: <out-dir>/review-backup-YYYYmmddTHHMMSSZ.tar.gz (contains db/, media/, MANIFEST.sha256). Mode 600.
# Off-server copies must be encrypted; see docs/DEPLOY.md.
set -euo pipefail

DATA_DIR="${REVIEW_DATA_DIR:-/data}"
OUT_DIR="${BACKUP_DIR:-/backups}"
KEEP="${BACKUP_KEEP:-14}"
while [ $# -gt 0 ]; do
  case "$1" in
    --data-dir) DATA_DIR="$2"; shift 2 ;;
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$KEEP" in ''|*[!0-9]*) echo "--keep must be a number" >&2; exit 2 ;; esac
[ "$KEEP" -ge 1 ] || { echo "--keep must be >= 1" >&2; exit 2; }
[ -d "$DATA_DIR" ] || { echo "data dir not found: $DATA_DIR" >&2; exit 1; }
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
command -v "$PY" >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 1; }

DB="${REVIEW_DB:-}"
if [ -z "$DB" ]; then
  found=()
  while IFS= read -r f; do found+=("$f"); done < <(find "$DATA_DIR" -maxdepth 1 -type f \( -name '*.sqlite3' -o -name '*.db' \) | sort)
  [ "${#found[@]}" -eq 1 ] || { echo "expected exactly one database file in $DATA_DIR, found ${#found[@]}; set REVIEW_DB" >&2; exit 1; }
  DB="${found[0]}"
fi
[ -f "$DB" ] || { echo "database not found: $DB" >&2; exit 1; }
MEDIA="${REVIEW_MEDIA_DIR:-$DATA_DIR/media}"

umask 077
mkdir -p "$OUT_DIR"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
# Stage on the backup volume, never in $TMPDIR: in the compose stack /tmp is a 64 MB tmpfs and the media is larger than that.
# (Needs free space on the backup volume of about the media size plus the archive.)
find "$OUT_DIR" -maxdepth 1 -name '.review-backup.*' -mmin +1440 -exec rm -rf {} + 2>/dev/null || true  # stale from a killed run
STAGE="$(mktemp -d "$OUT_DIR/.review-backup.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/db" "$STAGE/media"

"$PY" - "$DB" "$STAGE/db/$(basename "$DB")" <<'PYEOF'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
a = sqlite3.connect("file:%s?mode=ro" % src, uri=True, timeout=30)
b = sqlite3.connect(dst)
with b:
    a.backup(b)
ok = b.execute("PRAGMA integrity_check").fetchone()[0]
a.close(); b.close()
if ok != "ok":
    sys.exit("integrity check of the backup copy failed: %s" % ok)
PYEOF

if [ -d "$MEDIA" ]; then
  tar -C "$MEDIA" -cf - . | tar -C "$STAGE/media" -xf -
fi
echo "$(basename "$DB")" > "$STAGE/DBNAME"
if command -v sha256sum >/dev/null 2>&1; then SHACMD=(sha256sum); else SHACMD=(shasum -a 256); fi
( cd "$STAGE" && find . -type f ! -name MANIFEST.sha256 -print0 | sort -z | xargs -0 "${SHACMD[@]}" > MANIFEST.sha256 )

ARCHIVE="$OUT_DIR/review-backup-$TS.tar.gz"
tar -C "$STAGE" -czf "$ARCHIVE.part" .
mv "$ARCHIVE.part" "$ARCHIVE"
echo "backup written: $ARCHIVE ($(wc -c < "$ARCHIVE") bytes)"

# Rotation: keep the newest $KEEP archives.
# shellcheck disable=SC2012
ls -1t "$OUT_DIR"/review-backup-*.tar.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | while IFS= read -r old; do
  rm -f -- "$old"; echo "rotated out: $old"
done
