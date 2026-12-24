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
EVERY=${ALIVE_EVERY:-30}            # seconds between the times it says it's there while a long job runs
case "$EVERY" in ''|*[!0-9]*|0*) EVERY=30 ;; esac
case "$KEEP" in ''|*[!0-9]*) KEEP=14 ;; esac
[ "$KEEP" -ge 1 ] || KEEP=1
case "$HOUR" in ''|*[!0-9]*) HOUR=3 ;; esac
case "$VERIFY_DAYS" in ''|*[!0-9]*) VERIFY_DAYS=30 ;; esac
umask 077
mkdir -p "$OUT" "$ST"

# What the pages read is put in place whole, and open to read: with PUID set they run as another user, and
# what this service makes is its own alone (umask).
put() { chmod 644 "$ST/$1.tmp" 2>/dev/null; mv "$ST/$1.tmp" "$ST/$1"; }

status() {  # status STATE MESSAGE [FILE] [BYTES]
  printf '{"state":"%s","message":"%s","file":"%s","bytes":%s,"at":"%s"}\n' \
    "$1" "$(printf '%s' "$2" | tr -d '"\\' | tr '\n' ' ' | cut -c1-300)" "${3:-}" "${4:-0}" \
    "$(date -u +%FT%TZ)" > "$ST/backup-status.json.tmp" && put backup-status.json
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
    > "$ST/backup-verify.json.tmp" && put backup-verify.json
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

rstatus() {  # rstatus STATE MESSAGE [ITEMS]
  printf '{"state":"%s","message":"%s","items":%s,"at":"%s"}\n' "$1" \
    "$(printf '%s' "$2" | tr -d '"\\' | tr '\n' ' ' | cut -c1-300)" "${3:-0}" "$(date -u +%FT%TZ)" \
    > "$ST/restore-status.json.tmp" && put restore-status.json
}

# A backup comes with the counters of its own day, so files added after a restore got numbers that other
# files had been given since that day, and whatever knows a file by its number (a thumbnail the browser
# keeps for a week, an offline file, a saved link) showed the wrong one. So before database $1 takes OneNAS's
# place, its counters go past those of the one that's there now. All of them: the pages remember their totals
# by one too (memo.py). And by a million, because until the moment the two change places a scan may be adding
# files, thousands a second.
# Nothing in here may stop a restore or its undo: it runs in a shell of its own (the round brackets) and
# never waits long. A counter that only one of the two has is passed over.
count_on() (
  export PGCONNECT_TIMEOUT=10 PGOPTIONS="-c statement_timeout=10s"
  used=$(psql -d "$PGDATABASE" -qAtc "SELECT coalesce(json_object_agg(sequencename, coalesce(last_value, 0)), '{}') FROM pg_sequences WHERE schemaname = 'public'") \
    && psql -d "$1" -qAt -v used="$used" > /dev/null <<'SQL'
SELECT format('SELECT setval(%L, %s)', format('%I.%I', s.schemaname, s.sequencename), greatest(coalesce(s.last_value, 0), u.value::bigint) + 1000000)
  FROM pg_sequences s JOIN json_each_text(:'used') u ON u.key = s.sequencename WHERE s.schemaname = 'public' \gexec
SQL
)

# Put database $1 in OneNAS's place and keep the one that was there as $2. Everyone's disconnected
# for a second; OneNAS connects again by itself.
swap() {
  count_on "$1" || echo "Couldn't carry over which numbers are in use, so new files may be given some that others had. The restore goes on." >&2
  psql -d postgres -qAt -v ON_ERROR_STOP=1 > /dev/null 2> "$ST/restore.log" <<SQL && return 0
DROP DATABASE IF EXISTS "$2" WITH (FORCE);
ALTER DATABASE "$PGDATABASE" WITH ALLOW_CONNECTIONS false;
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$PGDATABASE' AND pid <> pg_backend_pid();
ALTER DATABASE "$PGDATABASE" RENAME TO "$2";
ALTER DATABASE "$1" RENAME TO "$PGDATABASE";
ALTER DATABASE "$2" WITH ALLOW_CONNECTIONS true;
SQL
  # it stopped partway: put the name back if it's free, and let everyone in again
  psql -d postgres -qAtc "SELECT 1 FROM pg_database WHERE datname = '$PGDATABASE'" 2>/dev/null | grep -q 1 \
    || psql -d postgres -qAtc "ALTER DATABASE \"$2\" RENAME TO \"$PGDATABASE\"" > /dev/null 2>&1
  psql -d postgres -qAtc "ALTER DATABASE \"$PGDATABASE\" WITH ALLOW_CONNECTIONS true" > /dev/null 2>&1
  return 1
}

# Put a backup in place of what's here now (Settings -> Backups -> Move or restore). It's restored next
# to the current database first; only when that worked do the two change places. The one that was
# here stays as <name>_before_restore, so "undo" can bring it back.
restore() {  # restore FILE | undo
  before="${PGDATABASE}_before_restore"; new="${PGDATABASE}_restoring"
  if [ "$1" = undo ]; then
    [ "$(psql -d postgres -qAtc "SELECT 1 FROM pg_database WHERE datname = '$before'" 2>/dev/null)" = 1 ] \
      || { rstatus failed "There's nothing to go back to."; return 1; }
    rstatus running "Putting back what was here before"
    dropdb --if-exists "$new" 2>/dev/null
    psql -d postgres -qAtc "ALTER DATABASE \"$before\" RENAME TO \"$new\"" > /dev/null 2> "$ST/restore.log" \
      && swap "$new" "$before" && { rstatus swapped "Back to how it was before the restore"; return 0; }
    rstatus failed "Couldn't go back: $(tail -c 200 "$ST/restore.log")"; return 1
  fi
  case "$1" in
    upload) file="$ST/restore/upload.dump" ;;
    onenas-*.dump) file="$OUT/$(basename "$1")" ;;
    *) rstatus failed "That isn't a OneNAS backup."; return 1 ;;
  esac
  [ -f "$file" ] || { rstatus failed "The backup file isn't there."; return 1; }
  rstatus running "Restoring next to what's here now"
  dropdb --if-exists --force "$new" 2>/dev/null
  if ! createdb "$new" 2> "$ST/restore.log" || ! pg_restore --exit-on-error --no-owner --no-privileges -d "$new" "$file" 2> "$ST/restore.log"; then
    dropdb --if-exists --force "$new" 2>/dev/null
    rstatus failed "The backup didn't restore, so nothing was changed: $(tail -c 200 "$ST/restore.log")"; return 1
  fi
  n=$(psql -d "$new" -qAtc "SELECT count(*) FROM items" 2>> "$ST/restore.log" | tr -d ' ')
  case "$n" in ''|*[!0-9]*) dropdb --if-exists --force "$new"; rstatus failed "That backup isn't from OneNAS, so nothing was changed."; return 1 ;; esac
  # Until you say your files are here too: no scan (it would forget every file it can't find) and no
  # off-site copy (it would clear out the copies there).
  psql -d "$new" -q > /dev/null 2>> "$ST/restore.log" <<'SQL'
INSERT INTO state (key, value) VALUES ('move_waiting', '1'), ('scan_requested', '0'),
  ('safety_hold', '{"at": "' || to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS+00:00') || '", "text": "Waiting for you to say your files are here, after a restore.", "by": "move"}')
  ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
SQL
  rstatus running "Changing places" "$n"
  if ! swap "$new" "$before"; then
    dropdb --if-exists --force "$new" 2>/dev/null
    rstatus failed "Couldn't put it in place, so nothing was changed: $(tail -c 200 "$ST/restore.log")"; return 1
  fi
  # Said before the file that was sent is cleared away, which can take a moment for a big one: stopped
  # in between, the backup would be in place and nothing would say so.
  rstatus swapped "Restored" "$n"
  rm -rf "$ST/restore"
}

# When this service starts, nothing is being backed up or restored. A "running" left behind is one that was
# cut short (the NAS restarted, or this service was rebuilt): say so, or the page waits for it for ever with
# its buttons off, and every new one is refused. A restore that was asked for and not begun still has its
# request, and the first turn of the loop takes it.
left_running() { grep -Eq '"state": ?"running"' "$ST/$1" 2>/dev/null; }

cut_short() {
  left_running backup-status.json && status failed "The backup was interrupted when the backup service restarted. Press Back up now to make a new one."
  [ ! -f "$ST/restore-request" ] && left_running restore-status.json || return 0
  # Up to the moment the two change places a restore only works next to what's here. After that, whether
  # they did change can't be told from here, but on the page it can: a backup that's in place asks for the
  # files. Starting it again then would throw away what was kept from before it.
  case "$(cat "$ST/restore-status.json")" in
    *'"message":"Putting back what was here before"'*) rstatus failed "Going back was interrupted when the backup service restarted." ;;
    *'"message":"Changing places"'*) rstatus failed "The restore was interrupted when the backup service restarted, just as the two changed places. If OneNAS asks here whether your files are on this NAS, the backup is in place. If not, start it again." ;;
    *) rstatus failed "The restore was interrupted when the backup service restarted, so nothing was changed. Start it again." ;;
  esac
}

verify_due() {  # true when the last check is VERIFY_DAYS or more ago
  [ "$VERIFY_DAYS" -gt 0 ] || return 1
  last=$(cat "$ST/backup-verify-day" 2>/dev/null) || return 0
  then=$(date -d "$last" +%s 2>/dev/null) || return 0
  [ $(( ($(date +%s) - then) / 86400 )) -ge "$VERIFY_DAYS" ]
}

# Says this service is there: the pages take it for gone once the time in this file is three minutes old.
# The time is worked out first and then written by the shell itself: while `date` wrote it, the file was
# empty for a moment, and a page that read it just then said the service wasn't running. The file has to be
# open to read, too: pages that run as another user (PUID) said the same all day where it was this service's
# alone (umask), until install.sh had been run a second time.
alive() {
  t=$(date -u +%s) && echo "$t" > "$ST/backup-alive" && chmod 644 "$ST/backup-alive" 2>/dev/null
}

cut_short
# A backup, a check or a restore can take longer than those three minutes, and each runs inside one turn
# of the loop below. So a helper says it too, for as long as this script is there.
if [ -z "$ONCE" ]; then
  ( while sleep "$EVERY" && kill -0 $$ 2>/dev/null; do alive; done ) &
fi
while true; do
  alive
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
  if [ -f "$ST/restore-request" ]; then
    what=$(head -c 200 "$ST/restore-request" | tr -d '\r\n')
    rm -f "$ST/restore-request"
    restore "$what"
  fi
  [ -n "$ONCE" ] && exit 0
  i=0; while [ $i -lt 12 ] && [ ! -f "$ST/restore-request" ]; do sleep 5; i=$((i + 1)); done
done
