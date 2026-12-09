#!/usr/bin/env bash
# Nightly encrypted-at-rest-friendly backup of the RoseBase database.
# Uses SQLite's online backup so it is safe while the app is running.
# Cron (as the app user):  15 3 * * *  /home/beaver/rosebase/scripts/backup.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DB="${ROSEBASE_DB:-$APP_DIR/instance/rosebase.sqlite3}"
DEST="${ROSEBASE_BACKUP_DIR:-$APP_DIR/backups}"
KEEP_DAYS="${ROSEBASE_BACKUP_DAYS:-14}"
mkdir -p "$DEST"
chmod 700 "$DEST"
STAMP="$(date +%Y%m%d-%H%M)"
python3 - "$DB" "$DEST/rosebase-$STAMP.sqlite3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()
PY
gzip "$DEST/rosebase-$STAMP.sqlite3"
chmod 600 "$DEST/rosebase-$STAMP.sqlite3.gz"
find "$DEST" -name 'rosebase-*.sqlite3.gz' -mtime +"$KEEP_DAYS" -delete
echo "Backup written: $DEST/rosebase-$STAMP.sqlite3.gz"
