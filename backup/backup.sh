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
VERIFY_DAYS=${BACKUP_VERIFY_DAYS:-30}   # restore the newest backup into a scratch database this often (0: never)
HOUR=${BACKUP_HOUR:-3}              # local hour to run at (TZ in .env)
ONCE=${ONCE:-}
case "$KEEP" in ''|*[!0-9]*) KEEP=14 ;; esac
[ "$KEEP" -ge 1 ] || KEEP=1
case "$HOUR" in ''|*[!0-9]*) HOUR=3 ;; esac
case "$VERIFY_DAYS" in ''|*[!0-9]*) VERIFY_DAYS=30 ;; esac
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
  # OneNAS's settings as a readable file (no passwords or keys), to load into a fresh install
  [ -f "$ST/onenas-settings.json" ] && cp "$ST/onenas-settings.json" "$OUT/onenas-$stamp.settings.json"
  chmod 600 "$OUT/onenas-$stamp".* 2>/dev/null
  # Keep the newest KEEP backups (a dump and its .env go together)
  ls -1 "$OUT"/onenas-*.dump 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
    rm -f "$old" "${old%.dump}.env" "${old%.dump}.settings.json"
  done
  date +%F > "$ST/backup-last-day"
  status done "Backed up" "onenas-$stamp.dump" "$(wc -c < "$OUT/onenas-$stamp.dump" | tr -d ' ')"
}

vstatus() {  # vstatus OK MESSAGE FILE ITEMS
  printf '{"ok":%s,"message":"%s","file":"%s","items":%s,"at":"%s"}\n' "$1" \
    "$(printf '%s' "$2" | tr -d '"\\' | tr '\n' ' ' | cut -c1-300)" "${3:-}" "${4:-0}" "$(date -u +%FT%TZ)" \
    > "$ST/backup-verify.json.tmp" && mv "$ST/backup-verify.json.tmp" "$ST/backup-verify.json"
}

# Restore the newest backup into a scratch database, count what came back, then drop it. A backup
# that can't be restored is no backup, and this is the only way to know.
verify() {
  latest=$(ls -1 "$OUT"/onenas-*.dump 2>/dev/null | sort -r | head -n 1)
  [ -n "$latest" ] || { vstatus false "There's no backup to check yet."; return 1; }
  scratch=onenas_restore_check
  dropdb --if-exists "$scratch" 2>/dev/null
  if ! createdb "$scratch" 2> "$ST/verify.log"; then
    vstatus false "Couldn't make a scratch database: $(tail -c 200 "$ST/verify.log")" "$(basename "$latest")"; return 1
  fi
  if ! pg_restore --exit-on-error --no-owner --no-privileges -d "$scratch" "$latest" 2> "$ST/verify.log"; then
    dropdb --if-exists "$scratch" 2>/dev/null
    vstatus false "The backup didn't restore: $(tail -c 200 "$ST/verify.log")" "$(basename "$latest")"; return 1
  fi
  n=$(psql -d "$scratch" -tAc "SELECT count(*) FROM items" 2>> "$ST/verify.log" | tr -d ' ')
  dropdb --if-exists "$scratch" 2>/dev/null
  case "$n" in ''|*[!0-9]*) vstatus false "The backup restored, but its file list couldn't be read." "$(basename "$latest")"; return 1 ;; esac
  vstatus true "Restored into a scratch database and read back" "$(basename "$latest")" "$n"
  date +%F > "$ST/backup-verify-day"
}

verify_due() {  # true when the last check is VERIFY_DAYS or more ago
  [ "$VERIFY_DAYS" -gt 0 ] || return 1
  last=$(cat "$ST/backup-verify-day" 2>/dev/null) || return 0
  then=$(date -d "$last" +%s 2>/dev/null) || return 0
  [ $(( ($(date +%s) - then) / 86400 )) -ge "$VERIFY_DAYS" ]
}

while true; do
  date -u +%s > "$ST/backup-alive"
  if [ -f "$ST/backup-request" ]; then
    rm -f "$ST/backup-request"
    run_backup
  elif [ "$(date +%H | sed 's/^0//')" -ge "$HOUR" ] 2>/dev/null && [ "$(cat "$ST/backup-last-day" 2>/dev/null)" != "$(date +%F)" ]; then
    run_backup && verify_due && verify
  fi
  if [ -f "$ST/verify-request" ]; then
    rm -f "$ST/verify-request"
    verify
  fi
  [ -n "$ONCE" ] && exit 0
  sleep 60
done
