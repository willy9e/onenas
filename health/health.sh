#!/bin/sh
# Every EVERY_MIN minutes (and when the Status page asks): smartctl's report for each drive it finds,
# saved as /state/smart/<n>.json, with the list of drives in /state/smart/scan.json.
# DRIVE_HEALTH=off in .env turns it off. /state/health-test ("<device> <type>", written by the Status
# page's "Run a short self-test") starts a drive's own short test; it's read again when that's done.
set -u
ST=${ST:-/state}
EVERY=${EVERY_MIN:-60}
case "$EVERY" in ''|*[!0-9]*) EVERY=60 ;; esac
ONCE=${ONCE:-}
mkdir -p "$ST/smart"

check() {
  tmp="$ST/smart/.new"; rm -rf "$tmp"; mkdir -p "$tmp"
  smartctl --scan-open -j > "$tmp/scan.json" 2> "$tmp/scan.err"
  n=0
  smartctl --scan-open 2>/dev/null | sed 's/#.*//' | while read -r dev opt type rest; do
    [ -n "$dev" ] || continue
    n=$((n + 1))
    if [ "$opt" = "-d" ] && [ -n "$type" ]; then
      smartctl -j -a -d "$type" "$dev" > "$tmp/$n.json" 2>/dev/null
    else
      smartctl -j -a "$dev" > "$tmp/$n.json" 2>/dev/null
    fi
  done
  rm -rf "$ST/smart/prev"; mkdir -p "$ST/smart/prev"
  mv "$ST/smart/"*.json "$ST/smart/prev/" 2>/dev/null
  mv "$tmp/"*.json "$ST/smart/" 2>/dev/null
  rm -rf "$tmp"
  date -u +%FT%TZ > "$ST/smart/checked"
}

while true; do
  date -u +%s > "$ST/health-alive"
  if [ "${DRIVE_HEALTH:-on}" = "off" ]; then
    rm -rf "$ST/smart"; mkdir -p "$ST/smart"; echo off > "$ST/smart/off"
  else
    rm -f "$ST/smart/off"
    last=$(cat "$ST/smart/checked-at" 2>/dev/null || echo 0)
    now=$(date -u +%s)
    if [ -f "$ST/health-request" ] || [ $((now - last)) -ge $((EVERY * 60)) ]; then
      rm -f "$ST/health-request"
      check
      echo "$now" > "$ST/smart/checked-at"
    fi
  fi
  if [ -f "$ST/health-test" ]; then
    read -r dev typ < "$ST/health-test" || true
    rm -f "$ST/health-test"
    case "$dev" in *..*|*[!A-Za-z0-9/_-]*) dev="" ;; /dev/?*) ;; *) dev="" ;; esac
    case "$typ" in ''|*[!A-Za-z0-9,_-]*) typ=auto ;; esac
    if [ -n "$dev" ]; then
      smartctl -t short -d "$typ" "$dev" > /dev/null 2>&1
      echo $(( $(date -u +%s) + 180 )) > "$ST/smart/test-until"
    fi
  fi
  tuntil=$(cat "$ST/smart/test-until" 2>/dev/null || echo 0)
  if [ "$tuntil" != 0 ] && [ "$(date -u +%s)" -ge "$tuntil" ]; then
    rm -f "$ST/smart/test-until"; touch "$ST/health-request"      # the test is done: read its result
  fi
  [ -n "$ONCE" ] && exit 0
  sleep 30
done
