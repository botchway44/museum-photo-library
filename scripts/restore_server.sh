#!/usr/bin/env bash
# Restore a backup made by backup_server.sh into the data directory.
# Usage: scripts/restore_server.sh [--data-dir DIR] [--yes] <backup-archive.tar.gz>
# STOP THE APP FIRST (docker compose stop app). The current database and media are not deleted: they are
# moved into DATA_DIR/pre-restore-<timestamp>/ so a mistaken restore can be undone.
set -euo pipefail

DATA_DIR="${REVIEW_DATA_DIR:-/data}"
ASSUME_YES=0
ARCHIVE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --data-dir) DATA_DIR="$2"; shift 2 ;;
    --yes) ASSUME_YES=1; shift ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    -*) echo "unknown argument: $1" >&2; exit 2 ;;
    *) ARCHIVE="$1"; shift ;;
  esac
done
[ -n "$ARCHIVE" ] && [ -f "$ARCHIVE" ] || { echo "usage: restore_server.sh [--data-dir DIR] [--yes] <archive>" >&2; exit 2; }
[ -d "$DATA_DIR" ] || { echo "data dir not found: $DATA_DIR" >&2; exit 1; }
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python

umask 077
# Stage inside the data directory (same volume as the destination, so the final step is a rename), never in $TMPDIR:
# in the compose stack /tmp is a 64 MB tmpfs. Needs free space on the data volume of about the size of the archive contents.
STAGE="$(mktemp -d "$DATA_DIR/.restore-stage.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
# Reject archives with absolute paths or parent-directory components.
if tar -tzf "$ARCHIVE" | grep -Eq '(^/|(^|/)\.\.(/|$))'; then
  echo "refusing archive with unsafe paths" >&2; exit 1
fi
tar -xzf "$ARCHIVE" -C "$STAGE"
[ -f "$STAGE/DBNAME" ] && [ -f "$STAGE/MANIFEST.sha256" ] || { echo "not a valid backup archive" >&2; exit 1; }
DBNAME="$(cat "$STAGE/DBNAME")"
case "$DBNAME" in */*|'') echo "bad database name in archive" >&2; exit 1 ;; esac

echo "Verifying checksums..."
( cd "$STAGE" && { shasum -a 256 -c MANIFEST.sha256 >/dev/null 2>&1 || sha256sum -c MANIFEST.sha256 >/dev/null 2>&1; } ) \
  || { echo "checksum verification FAILED; archive is damaged" >&2; exit 1; }
echo "Checking database integrity..."
"$PY" - "$STAGE/db/$DBNAME" <<'PYEOF'
import sqlite3, sys
c = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
r = c.execute("PRAGMA integrity_check").fetchone()[0]
n = c.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
if r != "ok" or n == 0:
    sys.exit("integrity check failed (%s, %d tables)" % (r, n))
print("database ok (%d tables)" % n)
PYEOF

echo
echo "About to REPLACE the data in: $DATA_DIR"
echo "  with backup: $ARCHIVE"
echo "Existing data will be moved aside into $DATA_DIR/pre-restore-<timestamp>/."
if [ "$ASSUME_YES" -ne 1 ]; then
  printf "Type RESTORE to continue: "
  read -r answer
  [ "$answer" = "RESTORE" ] || { echo "aborted"; exit 1; }
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
ASIDE="$DATA_DIR/pre-restore-$TS"
mkdir -p "$ASIDE"
shopt -s nullglob dotglob
for f in "$DATA_DIR"/*; do
  case "$f" in "$DATA_DIR"/pre-restore-*|"$STAGE") continue ;; esac
  mv -- "$f" "$ASIDE/"
done
mv -- "$STAGE/db/$DBNAME" "$DATA_DIR/$DBNAME"
mkdir -p "$STAGE/media"   # an archive of a server with no media has an empty (or missing) media directory
mv -- "$STAGE/media" "$DATA_DIR/media"
echo "restored. Previous data kept in $ASIDE (delete it once you are satisfied)."
echo "Start the app again: docker compose start app"
