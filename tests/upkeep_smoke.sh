#!/bin/bash
# With real Docker (CI): what keeps OneNAS running by itself.
#  - every container with a health check becomes healthy (the pages, the worker, the inbox, the document reader)
#  - the document reader stops when there's nothing to read, and starts again when a file needs it
#  - a container that stops answering is restarted by the updater, and System check says so
#  - a volume on LVM is listed by the drive health service (they were left out before 0.23.1)
# Works in a temporary copy. Usage: bash tests/upkeep_smoke.sh   (from the repository; needs sudo for the LVM part)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/onenasup"; P=onenasup
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups "$T/nas/Docs"
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"; echo "APPDATA=$T"; echo "ONENAS_FOLDER=$P"; echo "COMPOSE_PROJECT_NAME=$P"
  echo "NAS_ROOT=$T/nas"; echo "VOLUME_ROOT=$T/nas"; echo "ONENAS_PORT=8499"; echo "READER_IDLE=25"; echo "SCAN_INTERVAL_MIN=1"
} > .env
sh scripts/upgrade-env.sh .
touch state/system-refresh-off        # not the monthly refresh in the middle of this (it runs at 4 in the morning, UTC here)
LV=""
finish() {
  code=$?
  if [ $code -ne 0 ]; then docker compose ps -a || true; tail -30 state/update.log || true; docker compose logs --tail 40 web worker tika updater health || true; fi
  docker rm -f "${P}-stuck" >/dev/null 2>&1 || true
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  if [ -n "$LV" ]; then sudo umount /mnt/onenas-lvtest 2>/dev/null || true; sudo vgchange -an onenastest >/dev/null 2>&1 || true; sudo losetup -d "$LV" 2>/dev/null || true; fi
  exit $code
}
trap finish EXIT
no() { echo "FAILED: $1"; exit 1; }
J="$T/jar"; U=http://127.0.0.1:8499
A() { curl -sS -b "$J" -c "$J" -H "Origin: $U" -H "Content-Type: application/json" "$@"; }
sql() { docker compose exec -T db psql -U onenas -d onenas -Atc "$1"; }
running() { [ "$(docker compose ps --status running -q "$1" | wc -l)" = 1 ]; }

echo "== a volume on LVM, the way UGREEN, Synology and QNAP build theirs"
if sudo -n true 2>/dev/null && command -v lvcreate >/dev/null; then
  truncate -s 200M "$T/lv.img"; LV=$(sudo losetup --find --show "$T/lv.img")
  sudo pvcreate -q "$LV" >/dev/null; sudo vgcreate -q onenastest "$LV" >/dev/null; sudo lvcreate -q -n volume1 -l 100%FREE onenastest >/dev/null
  sudo mkfs.ext4 -q -L LVTEST /dev/onenastest/volume1
  # The system notes a new volume's label a moment later, and now and then misses it: have it look again until
  # it's there, or OneNAS has no label to find
  for _ in $(seq 1 15); do
    [ "$(lsblk -dno LABEL /dev/onenastest/volume1)" = LVTEST ] && break
    sudo udevadm trigger --action=change "$(readlink -f /dev/onenastest/volume1)" || true; sudo udevadm settle --timeout=10 || true; sleep 1
  done
  [ "$(lsblk -dno LABEL /dev/onenastest/volume1)" = LVTEST ] || no "this machine itself doesn't see the volume's label (nothing to do with OneNAS)"
  sudo mkdir -p /mnt/onenas-lvtest; sudo mount /dev/onenastest/volume1 /mnt/onenas-lvtest
else
  echo "(no sudo or LVM here: skipping that part)"
fi

echo "== everything comes up healthy"
docker compose up -d --build --wait --wait-timeout 600 db tika web worker intake updater health || no "not everything became healthy"
docker compose ps --format '{{.Service}} {{.Status}}'
for s in tika web worker intake; do docker compose ps --format '{{.Service}} {{.Status}}' | grep -q "^$s .*(healthy)" || no "$s isn't healthy"; done
docker inspect "$(docker compose ps -q web)" --format '{{.HostConfig.LogConfig.Config}} {{.HostConfig.Memory}}' | tee /dev/stderr | grep -q "max-size:10m" || no "no log cap on web"
# The database and the document reader have ceilings too, worked out by upgrade-env.sh for this machine
grep -E "^(READER_CONFIG|READER_LIMIT|DB_LIMIT)=" .env
for svc in db tika; do
  m=$(docker inspect "$(docker compose ps -q $svc)" --format '{{.HostConfig.Memory}}'); echo "$svc ceiling: $m"
  [ "$m" -ge 2000000000 ] || no "no memory ceiling on $svc"
done
docker compose exec -T tika sh -c 'grep -o "\"numClients\": [0-9]*" /tika-config.json' || no "the document reader has no settings file"
A $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null || no "couldn't set a password"

if [ -n "$LV" ]; then
  echo "== the drive health service lists the LVM volume"
  for _ in $(seq 1 30); do [ -f state/storage/lsblk.json ] && break; sleep 2; done
  grep -q "onenastest-volume1" state/storage/lsblk.json || no "the LVM volume isn't in the device list: $(head -c 600 state/storage/lsblk.json)"
  echo "device list from: $(cat state/storage/lsblk-from)"; [ "$(cat state/storage/lsblk-from)" != here ] || no "only this container's own list was possible"
  jq -c '[.. | objects | select(.name == "onenastest-volume1")][0] | del(.children)' state/storage/lsblk.json
  jq -e '[.. | objects | select(.name == "onenastest-volume1" and .type == "lvm")] | length > 0' state/storage/lsblk.json >/dev/null || no "it's there, but not as an LVM volume"
  # The label comes from a second list the health service writes just after the first one. It looks by itself
  # every five minutes, so ask it to look again (as Settings does) rather than judge by its first look alone
  for i in $(seq 1 45); do
    A $U/api/storage | jq -c '.volumes[] | select(.path == "/mnt/onenas-lvtest") | {path, fstype, device, label}' > "$T/vol"
    jq -e '.label == "LVTEST"' "$T/vol" >/dev/null 2>&1 && break
    [ $((i % 15)) != 5 ] || A -X POST $U/api/storage/refresh >/dev/null
    sleep 2
  done
  cat "$T/vol"
  jq -e '.fstype == "ext4" and .label == "LVTEST"' "$T/vol" >/dev/null || echo "label as the health container saw it: $(jq -c '[.. | objects | select(.name == "onenastest-volume1")][0] | {label, fstype}' state/storage/lsblk-here.json 2>&1)"
  jq -e '.fstype == "ext4" and .label == "LVTEST"' "$T/vol" >/dev/null || no "the volume isn't listed: $(A $U/api/storage | jq -c '[.volumes[].path]')"
fi

echo "== the document reader rests, then wakes for a file"
for _ in $(seq 1 40); do running tika || break; sleep 3; done
running tika && no "the document reader never stopped: $(sql "SELECT key, value FROM state WHERE key LIKE 'reader%'")"
echo "stopped; memory in use now: $(free -m | awk '/Mem:/ {print $3}') MB"
A -X POST $U/api/selfcheck/reading | jq -c '{state, said}' | tee "$T/chk"; jq -e '.state == "ok"' "$T/chk" >/dev/null || no "System check didn't wake it"
for _ in $(seq 1 40); do running tika || break; sleep 3; done
running tika && no "it didn't rest again after the check"
printf '<html><body><h1>Lease</h1><p>Residential lease agreement between Oak LLC and Dana, ending August 31, 2026. Reference 4711.</p></body></html>' > "$T/nas/Docs/lease.html"
A -X POST $U/api/scan >/dev/null
s=$(date +%s)
for _ in $(seq 1 80); do [ "$(sql "SELECT count(*) FROM items WHERE name = 'lease.html' AND status = 'done' AND text_content LIKE '%4711%'")" = 1 ] && break; sleep 3; done
[ "$(sql "SELECT count(*) FROM items WHERE name = 'lease.html' AND status = 'done' AND text_content LIKE '%4711%'")" = 1 ] || no "the file wasn't read: $(sql "SELECT name, status, error FROM items")"
echo "read $(( $(date +%s) - s )) s after it appeared (the reader had to start)"; running tika || echo "(and it's resting again already)"

echo "== a second scan rewrites nothing, and the search index is rebuilt under the ceiling"
for _ in $(seq 1 40); do [ "$(sql "SELECT value FROM state WHERE key = 'scan_running'")" != 1 ] && break; sleep 2; done
t0=$(sql "SELECT now()")
A -X POST $U/api/scan >/dev/null; sleep 3
for _ in $(seq 1 40); do [ "$(sql "SELECT value FROM state WHERE key = 'scan_running'")" != 1 ] && [ "$(sql "SELECT value FROM state WHERE key = 'scan_requested'")" != 1 ] && break; sleep 2; done
sleep 3
[ "$(sql "SELECT count(*) FROM items")" -ge 1 ] || no "nothing is indexed"
# seen_at is only written for a file that's new or changed: none was
[ "$(sql "SELECT count(*) FROM items WHERE seen_at >= '$t0'")" = 0 ] || no "a scan with nothing changed rewrote files' rows: $(sql "SELECT path FROM items WHERE seen_at >= '$t0'")"
sql "SELECT value FROM state WHERE key = 'scan_stats'" | jq -c '.[-1]' || no "no scan times kept"
sql "CREATE TABLE bench_v AS SELECT g AS id, (SELECT array_agg(random())::vector(768) FROM generate_series(1, 768) x WHERE g IS NOT NULL) AS embedding FROM generate_series(1, 4000) g" >/dev/null
sql "CREATE INDEX bench_v_idx ON bench_v USING hnsw (embedding vector_cosine_ops)" || no "a search index couldn't be built under the ceiling"
echo "database memory after building a search index: $(docker stats --no-stream --format '{{.MemUsage}}' "$(docker compose ps -q db)")"
sql "DROP TABLE bench_v" >/dev/null
running db || no "the database didn't stay up"

echo "== Compact database, by the worker"
A $U/api/database | jq -c '{size, free, worth, running}' || no "no database sizes"
A -X POST $U/api/database/compact >/dev/null
for _ in $(seq 1 60); do [ "$(A $U/api/database | jq -r .running)" = false ] && break; sleep 2; done
A $U/api/database | jq -ce 'select(.running == false and .last.after > 0) | .last' || no "the database wasn't compacted: $(A $U/api/database)"
[ "$(sql "SELECT count(*) FROM items")" -ge 1 ] || no "the index is empty after compacting"

echo "== the worker built for an Intel graphics chip, and back (asked for the way Settings does)"
{ echo openvino > state/chip-request; } 2>/dev/null || echo openvino | sudo tee state/chip-request >/dev/null
for _ in $(seq 1 120); do [ "$(cat state/chip-status 2>/dev/null)" = openvino ] || [ "$(cat state/chip-status 2>/dev/null)" = failed ] && [ ! -f state/chip-request ] && break; sleep 5; done
[ "$(cat state/chip-status 2>/dev/null)" = openvino ] || { grep -n -i -B3 -A6 "error\|^E: \|unable to\|no matching\|could not\|exit code" state/update.log | cut -c1-260 | tail -70; no "the worker wasn't built for the chip: $(cat state/chip-status 2>/dev/null)"; }
grep -q '^PHOTO_CHIP=openvino$' .env || no "PHOTO_CHIP isn't in .env"
for _ in $(seq 1 30); do running worker && break; sleep 2; done
docker compose exec -T worker python -c "
import onnxruntime as o, os
print('runtime', o.__version__, o.get_available_providers(), 'OpenCL drivers:', os.listdir('/etc/OpenCL/vendors'))
assert 'OpenVINOExecutionProvider' in o.get_available_providers()
from onenas import pictures
assert pictures.chip_wanted()
kept = pictures._chip_kept()          # 0.23.7 kept it where this container can only read
assert kept and os.access(kept, os.W_OK), kept
print('the chip set-up is kept in', kept, pictures._chip_providers()[0])
" || no "the worker has no OpenVINO in it"
{ echo off > state/chip-request; } 2>/dev/null || echo off | sudo tee state/chip-request >/dev/null
for _ in $(seq 1 120); do [ "$(cat state/chip-status 2>/dev/null)" = off ] && [ ! -f state/chip-request ] && break; sleep 5; done
[ "$(cat state/chip-status 2>/dev/null)" = off ] || no "the worker wasn't built back: $(cat state/chip-status 2>/dev/null)"
grep -q '^PHOTO_CHIP=' .env && no "PHOTO_CHIP is still in .env"
for _ in $(seq 1 30); do running worker && break; sleep 2; done
docker compose exec -T worker python -c "import onnxruntime as o; assert o.get_available_providers() == ['CPUExecutionProvider'] or 'OpenVINOExecutionProvider' not in o.get_available_providers(), o.get_available_providers(); print('back to', o.__version__)" || no "the plain runtime isn't back"

echo "== Download diagnostics"
A -D "$T/dh" -o "$T/diag.txt" $U/api/diagnostics
grep -qi 'content-disposition: attachment; filename="onenas-diagnostics-' "$T/dh" || no "it isn't offered as a file: $(cat "$T/dh")"
for part in "== background jobs: what's waiting, and the pace" "== memory while each job ran" "== this NAS" "== containers" "== last full scans" "== what's indexed" "== database" "== drives and volumes" "== last warnings: worker"; do
  grep -qF "$part" "$T/diag.txt" || no "diagnostics has no \"$part\""
done
grep -n "couldn't be read:" "$T/diag.txt" && no "a part of diagnostics couldn't be read"
grep -q "$(grep '^DB_PASSWORD=' .env | cut -d= -f2)" "$T/diag.txt" && no "the database password is in diagnostics"
sed -n '1,40p' "$T/diag.txt" | cut -c1-200

echo "== Restart OneNAS, from Settings"
was=$(docker inspect "$(docker compose ps -q web)" --format '{{.State.StartedAt}}'); dbwas=$(docker inspect "$(docker compose ps -q db)" --format '{{.State.StartedAt}}')
A -X POST $U/api/updates/restart | jq -e .ok >/dev/null || no "the restart wasn't accepted"
for _ in $(seq 1 40); do [ "$(docker inspect "$(docker compose ps -q web)" --format '{{.State.StartedAt}}')" != "$was" ] && break; sleep 2; done
[ "$(docker inspect "$(docker compose ps -q web)" --format '{{.State.StartedAt}}')" != "$was" ] || no "the pages weren't restarted"
[ "$(docker inspect "$(docker compose ps -q db)" --format '{{.State.StartedAt}}')" = "$dbwas" ] || no "the database was restarted too"
for _ in $(seq 1 60); do curl -sf $U/api/health >/dev/null && break; sleep 2; done
A $U/api/config | jq -e .version >/dev/null || no "not back, or signed out, after the restart"
echo "back, still signed in"

echo "== a container that stops answering is restarted"
docker run -d --name "${P}-stuck" --label com.docker.compose.project=$P --label com.docker.compose.service=stuck --health-cmd false --health-interval 2s --health-retries 1 alpine:3.24 sleep 900 >/dev/null
for _ in $(seq 1 50); do grep -q " stuck$" state/restarts.log 2>/dev/null && break; sleep 3; done
grep -q " stuck$" state/restarts.log || no "the updater didn't restart it: $(docker inspect "${P}-stuck" --format '{{.State.Health.Status}}')"
[ "$(docker inspect "${P}-stuck" --format '{{.RestartCount}}{{.State.StartedAt}}')" != "" ] && cat state/restarts.log
sleep 70; [ "$(grep -c " stuck$" state/restarts.log)" = 1 ] || no "restarted more than once in half an hour"
A -X POST $U/api/selfcheck/restarts | jq -c '{state, said}'
echo "All good"
