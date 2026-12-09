#!/usr/bin/env bash
# Nightly encrypted-at-rest-friendly backup of the MassAction database.
# Uses SQLite's online backup so it is safe while the app is running.
# Cron (as the app user):  15 3 * * *  /home/beaver/massaction/scripts/backup.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DB="${MASSACTION_DB:-$APP_DIR/instance/massaction.sqlite3}"
DEST="${MASSACTION_BACKUP_DIR:-$APP_DIR/backups}"
KEEP_DAYS="${MASSACTION_BACKUP_DAYS:-14}"
mkdir -p "$DEST"
chmod 700 "$DEST"
STAMP="$(date +%Y%m%d-%H%M)"
python3 - "$DB" "$DEST/massaction-$STAMP.sqlite3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()
PY
gzip "$DEST/massaction-$STAMP.sqlite3"
chmod 600 "$DEST/massaction-$STAMP.sqlite3.gz"
find "$DEST" -name 'massaction-*.sqlite3.gz' -mtime +"$KEEP_DAYS" -delete
echo "Backup written: $DEST/massaction-$STAMP.sqlite3.gz"
