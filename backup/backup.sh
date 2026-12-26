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

# A message, as it can stand in those files. What Postgres says can have tabs in it ("Is the server running on that
# host?" comes after one, and so does each part of a line that couldn't be read back), and only its end is told, which
# can begin with half a letter of a file's name. With either in it the pages couldn't read the file, and said nothing
# of a backup, a check or a restore that had failed.
plain() ( export LC_ALL=C; printf '%s' "$1" | tr -d '"\\' | tr '[:cntrl:]' ' ' | cut -c1-300 | iconv -c -f UTF-8 -t UTF-8 2>/dev/null )

# One of those files, written whole and then put in place. When that can't be done (the disk with OneNAS's state on it
# is full), what was to be said is kept and tried again at each turn of the loop at the end: the page would go on
# showing the last thing that could be written, for a backup and a restore "running" and for a check the one before it.
unsaid_backup=; unsaid_check=; unsaid_restore=
say() {  # say FILE LINE
  printf '%s\n' "$2" > "$ST/$1.tmp" && put "$1"
}

# For as long as a backup is being made a file says so, and "running" tells the page to look for it (busy). That file
# can be taken away on a full disk too. So the page knows that a backup has ended also when how it ended couldn't be
# written down, and doesn't wait for it for good with "Back up now" refused.
status() {  # status STATE MESSAGE [FILE] [BYTES]
  busy=
  [ "$1" != running ] || { true > "$ST/backup-busy" && busy=',"busy":true'; } 2>/dev/null
  unsaid_backup=$(printf '{"state":"%s","message":"%s","file":"%s","bytes":%s,"at":"%s"%s}' \
    "$1" "$(plain "$2")" "${3:-}" "${4:-0}" "$(date -u +%FT%TZ)" "$busy")
  say backup-status.json "$unsaid_backup" && unsaid_backup=
  [ "$1" = running ] || rm -f "$ST/backup-busy"
  [ -z "$unsaid_backup" ]
}

# With PUID set the backups are that user's too, or the pages couldn't open one, to send it off-site or to hand
# it out for a new NAS. They're still nobody else's: every key is in them.
hand_over() { [ -z "${PUID:-}" ] || chown "$PUID:${PGID:-$PUID}" "$@" 2>/dev/null; }

# A file that goes with a backup, copied beside it. Whether it got there whole is looked at, and not left to cp alone:
# on a disk that fills up just then a copy can be there and empty.
copied() {  # copied FROM TO
  cp "$1" "$2" 2> "$ST/backup.log" && [ "$(wc -c < "$1" | tr -d ' ')" = "$(wc -c < "$2" | tr -d ' ')" ] && return 0
  [ -s "$ST/backup.log" ] || echo "it came out shorter than the file itself. Is the disk with the backups full?" > "$ST/backup.log"
  return 1
}

run_backup() {
  stamp=$(date +%Y-%m-%d_%H%M)
  part="$OUT/.onenas-$stamp"
  status running "Backing up"
  if ! pg_dump -Fc -f "$part.dump.part" 2> "$ST/backup.log"; then
    rm -f "$part.dump.part"
    status failed "The database backup failed: $(tail -c 200 "$ST/backup.log")"
    return 1
  fi
  # A backup is the database with OneNAS's .env beside it, and its settings as a readable file (no passwords or
  # keys), to load into a fresh install. Without one of them that was there to copy it's no backup: it isn't left
  # looking like one, the day isn't done, and the older ones stay until there's a whole one, one that was made in
  # the same minute too. So the three get their names once all of them are there, and the dump last: the pages and
  # the copy off-site go by that.
  base="$OUT/onenas-$stamp"; lost=
  if [ -f "$ENVF" ] && ! copied "$ENVF" "$part.env.part"; then lost="The backup's copy of .env (the keys and passwords)"
  elif [ -f "$ST/onenas-settings.json" ] && ! copied "$ST/onenas-settings.json" "$part.settings.json.part"; then lost="The backup's copy of the settings"
  fi
  for f in env settings.json dump; do
    [ -n "$lost" ] || [ ! -f "$part.$f.part" ] || mv "$part.$f.part" "$base.$f" 2> "$ST/backup.log" || lost="The backup"
  done
  if [ -n "$lost" ]; then
    rm -f "$part".*.part
    [ -s "$base.dump" ] || rm -f "$base.dump" "$base.env" "$base.settings.json"
    status failed "$lost couldn't be written to the backup folder, so this backup wasn't kept: $(tail -c 170 "$ST/backup.log")"
    return 1
  fi
  chmod 600 "$base".* 2>/dev/null
  hand_over "$base".*
  # Keep the newest KEEP backups (a dump and its .env go together)
  ls -1 "$OUT"/onenas-*.dump 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
    rm -f "$old" "${old%.dump}.env" "${old%.dump}.settings.json"
  done
  date +%F > "$ST/backup-last-day"
  status done "Backed up" "onenas-$stamp.dump" "$(wc -c < "$OUT/onenas-$stamp.dump" | tr -d ' ')"
}

vstatus() {  # vstatus OK MESSAGE FILE ITEMS
  unsaid_check=$(printf '{"ok":%s,"message":"%s","file":"%s","items":%s,"at":"%s"}' "$1" \
    "$(plain "$2")" "${3:-}" "${4:-0}" "$(date -u +%FT%TZ)")
  say backup-verify.json "$unsaid_check" && unsaid_check=
  [ -z "$unsaid_check" ]
}

# Restore the newest backup into a scratch database, count what came back, then drop it. A backup
# that can't be restored is no backup, and this is the only way to know.
scratch=onenas_restore_check
verify() {
  latest=$(ls -1 "$OUT"/onenas-*.dump 2>/dev/null | sort -r | head -n 1)
  [ -n "$latest" ] || { vstatus false "There's no backup to check yet."; return 1; }
  dropdb --if-exists "$scratch" 2>/dev/null
  stale_scratch=1                  # until it's gone again
  if ! createdb "$scratch" 2> "$ST/verify.log"; then
    vstatus false "Couldn't make a scratch database: $(tail -c 200 "$ST/verify.log")" "$(basename "$latest")"; return 1
  fi
  if ! pg_restore --exit-on-error --no-owner --no-privileges -d "$scratch" "$latest" 2> "$ST/verify.log"; then
    clear_scratch
    vstatus false "The backup didn't restore: $(tail -c 200 "$ST/verify.log")" "$(basename "$latest")"; return 1
  fi
  n=$(psql -d "$scratch" -tAc "SELECT count(*) FROM items" 2>> "$ST/verify.log" | tr -d ' ')
  clear_scratch
  case "$n" in ''|*[!0-9]*) vstatus false "The backup restored, but its file list couldn't be read." "$(basename "$latest")"; return 1 ;; esac
  vstatus true "Restored into a scratch database and read back" "$(basename "$latest")" "$n"
  date +%F > "$ST/backup-verify-day"
}

# A check that was cut short (the NAS restarted, this service was rebuilt) left its scratch database there, as big as
# OneNAS's own, until the next check: a month, or for good with the check switched off. Nothing is being checked when
# this service starts, so it's cleared away then: at the first turn of the loop below at which the database answers.
# The same when Postgres itself has gone away in the middle of a check (out of memory, or there was no room for a second
# one as big): asked to clear up right after that it can't yet.
stale_scratch=1
clear_scratch() {
  [ -n "$stale_scratch" ] && [ "$scratch" != "${PGDATABASE:-}" ] || return 0
  PGCONNECT_TIMEOUT=10 dropdb --if-exists --force "$scratch" 2>/dev/null && stale_scratch=
}

rstatus() {  # rstatus STATE MESSAGE [ITEMS]
  unsaid_restore=$(printf '{"state":"%s","message":"%s","items":%s,"at":"%s"}' "$1" \
    "$(plain "$2")" "${3:-0}" "$(date -u +%FT%TZ)")
  say restore-status.json "$unsaid_restore" && unsaid_restore=
  [ -z "$unsaid_restore" ]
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

# The names the databases go by around a restore: what came out of the backup, what was here before it (kept,
# so "undo" can bring it back), and what had been kept until then.
new="${PGDATABASE:-}_restoring"; before="${PGDATABASE:-}_before_restore"; older="${PGDATABASE:-}_older"

# A database's own number, which it keeps whatever it's called
number() { psql -d postgres -qAtc "SELECT oid FROM pg_database WHERE datname = '$1'" 2>/dev/null; }

# Going back a second time leads to the restored backup again. Of the two that change places then it's the one with the
# higher number: they count up, and it was made after what was here before it.
is_backup() {  # is_backup NUMBER NAME: whether the database with that number is, rather than the one of that name
  other=$(number "$2"); [ -n "$other" ] && [ "$1" -gt "$other" ]
}

# Which one is about to take OneNAS's place, written to the disk at once (sync): after a power cut this note has
# to be there, and the request for the restore has to be gone, or it would be done a second time. On a full disk
# there's none rather than an empty one, which would say that what's in $new can go.
note() {
  if echo "$*" > "$ST/restore-swap"; then sync "$ST/restore-swap" "$ST" 2>/dev/null || true
  else rm -f "$ST/restore-swap"; return 1; fi
}

# The same for what's left to be put right, or cleared away, once the database answers again. With no room for the note it's
# kept in mind: it can be what was restored so far that takes the room up, and nothing else would ever clear that away.
unnoted=
later() { note - "$1" || unnoted=$1; }  # later restore|undo

# Put database $1 in OneNAS's place and keep the one that was there as $before. Everyone's disconnected for a
# second; OneNAS connects again by itself. All the names change at once or not at all, so whatever goes wrong
# in between (somebody doesn't leave in time, this service is stopped, the power goes), OneNAS keeps its
# database, and what was kept to go back to is still there. Only the door is closed before that, or everyone
# would be back in straight away; settle opens it again.
swap() {  # swap DATABASE restore|undo [ITEMS]
  coming=$(number "$1"); coming=${coming:-0}
  # Without that number nobody could tell afterwards whether they have changed places, so then they don't
  if note "$coming" "$2" "${3:-0}" 2> "$ST/restore.log" && [ "$coming" != 0 ]; then
    count_on "$1" || echo "Couldn't carry over which numbers are in use, so new files may be given some that others had. The restore goes on." >&2
    psql -d postgres -qAt -v ON_ERROR_STOP=1 > /dev/null 2>> "$ST/restore.log" <<SQL
SET client_min_messages TO warning;
DROP DATABASE IF EXISTS "$older" WITH (FORCE);
ALTER DATABASE "$PGDATABASE" WITH ALLOW_CONNECTIONS false;
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('$PGDATABASE', '$before', '$1') AND pid <> pg_backend_pid();
BEGIN;
SELECT 'ALTER DATABASE "$before" RENAME TO "$older"' FROM pg_database WHERE datname = '$before' AND datname <> '$1' \gexec
ALTER DATABASE "$PGDATABASE" RENAME TO "${PGDATABASE}_leaving";
ALTER DATABASE "$1" RENAME TO "$PGDATABASE";
ALTER DATABASE "${PGDATABASE}_leaving" RENAME TO "$before";
ALTER DATABASE "$before" WITH ALLOW_CONNECTIONS true;
COMMIT;
SQL
  fi
  settle "$coming" "$2" "${3:-0}"
}

# Open the door again, say how changing places ended, and clear away what isn't needed any more. Whether they did
# is told by the number in the note, so also when this service was stopped in the middle: the loop below comes back
# here for as long as there's a note. Returns 1 while the database doesn't answer, as just after a power cut, or while
# the one that's to have its name back can't be given it. With none that could have it there's nothing to wait for.
settle() {  # settle NUMBER restore|undo [ITEMS]. "-" for NUMBER: what there is to say has been said (cut_short)
  # An older version of this script changed the names one by one. What it left without its name gets it back.
  now=$(psql -d postgres -qAt 2>/dev/null <<SQL
SELECT 'ALTER DATABASE "$before" RENAME TO "$PGDATABASE"' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '$PGDATABASE') \gexec
SELECT 'ALTER DATABASE "$new" RENAME TO "$before"' WHERE '$1 $2' = '- undo' AND NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '$before') \gexec
SELECT format('ALTER DATABASE %I WITH ALLOW_CONNECTIONS true', datname) FROM pg_database WHERE datname IN ('$PGDATABASE', '$before') AND NOT datallowconn \gexec
SELECT coalesce((SELECT oid::text FROM pg_database WHERE datname = '$PGDATABASE'), (SELECT '' FROM pg_database WHERE datname = '$before'), 'none');
SQL
) && [ -n "$now" ] || return 1
  if [ "$1" = "$now" ]; then
    # Said before anything is cleared away, which can take a moment for something big: stopped in between, the
    # backup would be in place and nothing would say so.
    if [ "$2" != undo ]; then rstatus swapped "Restored" "${3:-0}"; rm -rf "$ST/restore"
    elif is_backup "$1" "$before"; then rstatus swapped "Back to the backup you restored"
    else rstatus swapped "Back to how it was before the restore"; fi
  else
    why=$(tail -c 200 "$ST/restore.log" 2>/dev/null); why=${why:-it was interrupted. Start it again.}
    [ "$2" = undo ] || dropdb --if-exists --force "$new" 2>/dev/null
    case "$1 $2" in
      -*) ;;
      *undo) rstatus failed "Couldn't go back, so nothing was changed: $why" ;;
      *) rstatus failed "Couldn't put it in place, so nothing was changed: $why" ;;
    esac
  fi
  # What had been kept until this restore. Postgres may go away just now, too: then it's tried once more when that's back.
  if dropdb --if-exists --force "$older" 2>/dev/null || [ "$1" = - ]; then rm -f "$ST/restore-swap"; else later "$2"; fi
}

# What has been restored so far can't be used: say why, and clear it away
give_up() {  # give_up MESSAGE
  dropdb --if-exists --force "$new" 2>/dev/null; cleared=$?
  rstatus failed "$1"
  # Postgres itself may have gone away in the middle of it (out of memory): then the loop below clears it when that's back
  [ $cleared = 0 ] || later restore
  return 1
}

# Put a backup in place of what's here now (Settings -> Backups -> Move or restore). It's restored next
# to the current database first; only when that worked do the two change places. The one that was
# here stays as <name>_before_restore, so "undo" can bring it back.
restore() {  # restore FILE | undo
  if [ "$1" = undo ]; then
    kept=$(number "$before") || { rstatus failed "The database doesn't answer, so nothing was changed. Try again in a few minutes."; return 1; }
    [ -n "$kept" ] || { rstatus failed "There's nothing to go back to."; return 1; }
    if is_backup "$kept" "${PGDATABASE:-}"; then rstatus running "Putting back the backup you restored"
    else rstatus running "Putting back what was here before"; fi
    swap "$before" undo; return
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
    give_up "The backup didn't restore, so nothing was changed: $(tail -c 200 "$ST/restore.log")"; return
  fi
  n=$(psql -d "$new" -qAtc "SELECT count(*) FROM items" 2>> "$ST/restore.log" | tr -d ' ')
  case "$n" in ''|*[!0-9]*) give_up "That backup isn't from OneNAS, so nothing was changed."; return ;; esac
  # Until you say your files are here too: no scan (it would forget every file it can't find) and no
  # off-site copy (it would clear out the copies there). One that doesn't know this isn't put in place.
  # And nothing has been said yet about where its folders are on this NAS: what the backup remembers of
  # that (movein.py, the last telling) was said where it was made.
  if ! psql -d "$new" -q -v ON_ERROR_STOP=1 > /dev/null 2>> "$ST/restore.log" <<'SQL'
INSERT INTO state (key, value) VALUES ('move_waiting', '1'), ('scan_requested', '0'),
  ('safety_hold', '{"at": "' || to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS+00:00') || '", "text": "Waiting for you to say your files are here, after a restore.", "by": "move"}')
  ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
DELETE FROM state WHERE key = 'move_told';
SQL
  then
    give_up "Couldn't put it in place, so nothing was changed: $(tail -c 200 "$ST/restore.log")"; return
  fi
  rstatus running "Changing places" "$n"
  swap "$new" restore "$n"
}

# When this service starts, nothing is being backed up or restored. A "running" left behind is one that was
# cut short (the NAS restarted, or this service was rebuilt): say so, or the page waits for it for ever with
# its buttons off, and every new one is refused. A restore that was asked for a moment ago and not begun still
# has its request, and the first turn of the loop takes it.
left_running() { grep -Eq '"state": ?"running"' "$ST/$1" 2>/dev/null; }

cut_short() {
  left_running backup-status.json && status failed "The backup was interrupted when the backup service restarted. Press Back up now to make a new one."
  rm -f "$ST/backup-busy"
  # What there was of it, up to the size of a whole one: nothing else would ever clear it away
  rm -f "$OUT"/.onenas-????-??-??_????.*.part
  # A restore that was asked for just before this service was stopped, and it's started days later: OneNAS has gone on
  # since, and all of that would make way for the backup. Only looked at here: in the loop below one can rightly
  # have waited this long, behind a backup or a check.
  if [ -n "$(find "$ST/restore-request" -mmin +15 2>/dev/null)" ]; then
    rm -f "$ST/restore-request"
    rstatus failed "The backup service wasn't running when you asked for this, so it wasn't done and nothing was changed. Ask for it again if you still want it."
    return
  fi
  # An older version of this script that couldn't go back had given what was kept the name of a restore that's under
  # way. It gets its own name back, or the next restore would throw it away.
  grep -q '"state":"failed","message":"Couldn.t go back: ' "$ST/restore-status.json" 2>/dev/null && [ -n "${PGDATABASE:-}" ] && later undo
  [ ! -f "$ST/restore-swap" ] && [ ! -f "$ST/restore-request" ] && left_running restore-status.json || return 0
  # Up to the moment the two change places a restore only works next to what's here, and from then on there's a
  # note, by which settle says how it ended. An older version of this script made none. Whether they did change
  # can't be told from here then, but on the page it can: a backup that's in place asks for the files. Starting
  # it again would throw away what was kept from before it.
  how=restore
  case "$(cat "$ST/restore-status.json")" in
    *'"message":"Putting back '*) how=undo; rstatus failed "Going back was interrupted when the backup service restarted." ;;
    *'"message":"Changing places"'*) rstatus failed "The restore was interrupted when the backup service restarted, just as the two changed places. If OneNAS asks here whether your files are on this NAS, the backup is in place. If not, start it again." ;;
    *) rstatus failed "The restore was interrupted when the backup service restarted, so nothing was changed. Start it again." ;;
  esac
  [ -z "${PGDATABASE:-}" ] || later "$how"      # what's left of it is put right or cleared away once the database answers
}

verify_due() {  # true when the last check is VERIFY_DAYS or more ago
  [ "$VERIFY_DAYS" -gt 0 ] || return 1
  last=$(cat "$ST/backup-verify-day" 2>/dev/null) || return 0
  then=$(date -d "$last" +%s 2>/dev/null) || return 0
  [ $(( ($(date +%s) - then) / 86400 )) -ge "$VERIFY_DAYS" ]
}

# A nightly backup that failed is tried again the same day, since what was in its way can be gone by then (the database was
# just starting, or somebody has made room on the disk): after a minute, after a quarter of an hour, and then once an hour.
# It was every minute until midnight, each time with the whole database read and written, for nothing.
failed=0; since=0                  # how many have failed, one after the other, and when the last one did
rested() {
  case "$failed" in 0|1) return 0 ;; 2) wait=900 ;; *) wait=3600 ;; esac
  gone=$(( $(date +%s) - since ))
  [ "$gone" -ge "$wait" ] || [ "$gone" -lt 0 ]       # (the clock was put back: it says nothing of how long it's been)
}

# A new database has no tables until OneNAS has started for the first time. The backup that was begun before that had nothing in
# it, and System check said until the next night that it couldn't be read. (If the database doesn't answer, the backup says so.)
filled() { [ "$(PGCONNECT_TIMEOUT=10 psql -qAtc "SELECT to_regclass('public.items') IS NULL" 2>/dev/null)" != t ]; }

# Says this service is there: the pages take it for gone once the time in this file is three minutes old.
# The time is worked out first and then written by the shell itself: while `date` wrote it, the file was
# empty for a moment, and a page that read it just then said the service wasn't running. The file has to be
# open to read, too: pages that run as another user (PUID) said the same all day where it was this service's
# alone (umask), until install.sh had been run a second time.
alive() {
  t=$(date -u +%s) && echo "$t" > "$ST/backup-alive" && chmod 644 "$ST/backup-alive" 2>/dev/null
}

cut_short
hand_over "$OUT"/onenas-????-??-??_????.*       # those from before PUID was set
# What an older version of this script has said was its own alone. It isn't said again before the next night, and for
# the check that can be a month.
chmod 644 "$ST/backup-status.json" "$ST/backup-verify.json" "$ST/restore-status.json" 2>/dev/null
# A backup, a check or a restore can take longer than those three minutes, and each runs inside one turn
# of the loop below. So a helper says it too, for as long as this script is there.
if [ -z "$ONCE" ]; then
  ( while sleep "$EVERY" && kill -0 $$ 2>/dev/null; do alive; done ) &
fi
while true; do
  alive
  # (why it couldn't be written is in this service's log from the first time)
  [ -z "$unsaid_backup" ] || { say backup-status.json "$unsaid_backup" && unsaid_backup=; } 2>/dev/null
  [ -z "$unsaid_check" ] || { say backup-verify.json "$unsaid_check" && unsaid_check=; } 2>/dev/null
  [ -z "$unsaid_restore" ] || { say restore-status.json "$unsaid_restore" && unsaid_restore=; } 2>/dev/null
  # Stopped in the middle of a restore: that's put right before anything else is begun. Until the database
  # answers nothing else would work either.
  if [ -f "$ST/restore-swap" ] || [ -n "$unnoted" ]; then
    coming=-; how=$unnoted; n=0
    [ ! -f "$ST/restore-swap" ] || read -r coming how n < "$ST/restore-swap"
    if settle "${coming:-0}" "${how:-restore}" "${n:-0}"; then unnoted=; elif [ -z "$ONCE" ]; then sleep 5; continue; fi
  fi
  clear_scratch
  if [ -f "$ST/backup-request" ]; then
    rm -f "$ST/backup-request"
    run_backup && failed=0
  elif [ "$(date +%H | sed 's/^0//')" -ge "$HOUR" ] 2>/dev/null && [ "$(cat "$ST/backup-last-day" 2>/dev/null)" != "$(date +%F)" ] && rested && filled; then
    if run_backup; then failed=0; verify_due && verify; else failed=$((failed + 1)); since=$(date +%s); fi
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
  i=0; while [ $i -lt 12 ] && [ ! -f "$ST/restore-request" ] && [ ! -f "$ST/restore-swap" ]; do sleep 5; i=$((i + 1)); done
done
