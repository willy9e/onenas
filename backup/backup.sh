#!/bin/sh
# OneNAS backup. Once a night (and when "Back up now" is pressed), saves OneNAS's own data:
# the database (tags, summaries, filing history, settings) and a copy of .env, into BACKUP_DIR.
# Your files aren't copied: they stay where they are. Keeps the newest BACKUP_KEEP backups.
#
# Restore: see "Backups" in the README.
set -u
OUT=${OUT:-/backups}                # where backups go (BACKUP_DIR in .env)
ST=${ST:-/state}                    # shared with the web page: requests and status
ENVF=${ENVF:-/app.env}              # OneNAS's .env, read-only
KEEP=${BACKUP_KEEP:-14}
HOUR=${BACKUP_HOUR:-3}              # local hour to run at (TZ in .env)
ONCE=${ONCE:-}
case "$KEEP" in ''|*[!0-9]*) KEEP=14 ;; esac
[ "$KEEP" -ge 1 ] || KEEP=1
case "$HOUR" in ''|*[!0-9]*) HOUR=3 ;; esac
umask 077
mkdir -p "$OUT" "$ST"

status() {  # status STATE MESSAGE [FILE] [BYTES]
  printf '{"state":"%s","message":"%s","file":"%s","bytes":%s,"at":"%s"}\n' \
    "$1" "$(printf '%s' "$2" | tr -d '"\\' | tr '\n' ' ' | cut -c1-300)" "${3:-}" "${4:-0}" \
    "$(date -u +%FT%TZ)" > "$ST/backup-status.json.tmp" && mv "$ST/backup-status.json.tmp" "$ST/backup-status.json"
}

run_backup() {
  stamp=$(date +%Y-%m-%d_%H%M)
  tmp="$OUT/.onenas-$stamp.dump.part"
  status running "Backing up"
  if ! pg_dump -Fc -f "$tmp" 2> "$ST/backup.log"; then
    rm -f "$tmp"
    status failed "The database backup failed: $(tail -c 200 "$ST/backup.log")"
    return 1
  fi
  mv "$tmp" "$OUT/onenas-$stamp.dump"
  [ -f "$ENVF" ] && cp "$ENVF" "$OUT/onenas-$stamp.env"
  chmod 600 "$OUT/onenas-$stamp".* 2>/dev/null
  # Keep the newest KEEP backups (a dump and its .env go together)
  ls -1 "$OUT"/onenas-*.dump 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
    rm -f "$old" "${old%.dump}.env"
  done
  date +%F > "$ST/backup-last-day"
  status done "Backed up" "onenas-$stamp.dump" "$(wc -c < "$OUT/onenas-$stamp.dump" | tr -d ' ')"
}

while true; do
  date -u +%s > "$ST/backup-alive"
  if [ -f "$ST/backup-request" ]; then
    rm -f "$ST/backup-request"
    run_backup
  elif [ "$(date +%H | sed 's/^0//')" -ge "$HOUR" ] 2>/dev/null && [ "$(cat "$ST/backup-last-day" 2>/dev/null)" != "$(date +%F)" ]; then
    run_backup
  fi
  [ -n "$ONCE" ] && exit 0
  sleep 60
done
