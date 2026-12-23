#!/bin/bash
# With real Docker (CI): an in-app update refreshes the database and the updater when their settings
# or files changed, keeps the data, and leaves them alone when nothing changed.
# Works in a temporary copy. Usage: bash tests/update_smoke.sh   (from the repository)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/onenassmoke"
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups "$T/nas"
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"
  echo "APPDATA=$T"
  echo "ONENAS_FOLDER=onenassmoke"
  echo "COMPOSE_PROJECT_NAME=onenassmoke"
  echo "NAS_ROOT=$T/nas"
  echo "VOLUME_ROOT=$T/nas"
} > .env
sh scripts/upgrade-env.sh .

finish() {
  code=$?
  if [ $code -ne 0 ]; then docker compose ps -a || true; docker compose logs --tail 30 db updater || true; cat state/update.log 2>/dev/null || true; fi
  docker compose down -v >/dev/null 2>&1 || true
  exit $code
}
trap finish EXIT
sql() { docker compose exec -T db psql -U onenas -d onenas -Atc "$1"; }
cid() { docker compose ps -q "$1"; }
upgrade() { docker compose exec -T updater sh /app/scripts/upgrade-env.sh /app; }
is() { [ "$1" = "$2" ] || { echo "FAILED: $3 (got '$1', expected '$2')"; exit 1; }; }

docker compose up -d --build --wait --wait-timeout 180 db tika updater
sql "CREATE TABLE keepme AS SELECT 42 AS n"
is "$(sql 'SHOW shared_buffers')" 256MB "the database's settings"
docker compose exec -T db df -m /dev/shm | tail -1 | awk '{exit !($2 >= 500)}'

# The first time the updater's Compose handles containers another Compose version made (install.sh
# uses the NAS's own), it may recreate them once: the two can fingerprint the same settings differently.
echo "== the updater takes over the containers install.sh started"
upgrade
is "$(sql 'SELECT n FROM keepme')" 42 "data kept when the updater takes over"

echo "== nothing changed: the same containers keep running"
db1=$(cid db); up1=$(cid updater); tika1=$(cid tika)
upgrade
is "$(cid db)" "$db1" "database left alone"
is "$(cid tika)" "$tika1" "Tika left alone"
is "$(cid updater)" "$up1" "updater left alone"

echo "== an update that changes the database's settings and the updater's script"
echo '{"state": "running"}' > state/update-status.json
echo "DB_MEMORY=128MB" >> .env
echo "# smoke-test marker" >> updater/updater.sh
upgrade
is "$(sql 'SHOW shared_buffers')" 128MB "new database settings"
is "$(sql 'SELECT n FROM keepme')" 42 "data kept"
is "$(cid updater)" "$up1" "updater kept while the update runs"
echo '{"state": "done"}' > state/update-status.json
ok=""
for _ in $(seq 1 40); do
  if docker compose exec -T updater grep -q "smoke-test marker" /updater.sh 2>/dev/null; then ok=1; break; fi
  sleep 3
done
is "$ok" 1 "updater replaced after the update"
sleep 5
is "$(docker inspect -f '{{.State.Running}}' "$(cid updater)")" true "new updater running"
is "$(docker ps -aq --filter name=onenassmoke-updater-refresh)" "" "helper gone"

# ---------------------------------------------------------------- the monthly refresh of the system tools
refresh() {  # asks for one and waits for how it ended
  rm -f state/system-refresh.json; touch state/system-refresh-now
  for _ in $(seq 1 260); do
    r=$(jq -r '.state // ""' state/system-refresh.json 2>/dev/null || true)
    case "$r" in done|failed) echo "$r"; return ;; esac; sleep 3
  done; echo timeout
}
echo "== the system tools are refreshed"
docker compose up -d --build web worker intake health
echo "== from 0.21.2, which had Tika 3"
git -C "$ROOT" fetch -q --depth 1 origin tag v0.21.2
cp docker-compose.yml "$T/new.yml"; git -C "$ROOT" show v0.21.2:docker-compose.yml > docker-compose.yml
docker compose up -d --no-deps tika
tikas() { docker inspect -f '{{.Config.Image}}' "$(cid tika)"; }
is "$(tikas)" apache/tika:3.4.0.0-full "Tika before the update"
cp "$T/new.yml" docker-compose.yml; upgrade
is "$(tikas)" "$(sed -n 's/^ *image: *\(apache\/tika.*\)/\1/p' docker-compose.yml)" "Tika after it"
docker compose exec -T worker python - <<'PY'
import requests
from onenas import extract
open("/tmp/a.txt", "w").write("Gutter cleaning 4711")
for ocr in (True, False):                # this version's way (it waits while Tika starts)
    assert "4711" in extract.tika("/tmp/a.txt", ocr=ocr)[0]
# the way of 0.21.2's worker, which is still running while an update goes on
r = requests.put("http://tika:9998/rmeta/text", data=open("/tmp/a.txt", "rb"), headers={"Accept": "application/json"}, timeout=60)
assert "4711" in r.json()[0]["X-TIKA:content"], r.text[:300]
print("read both ways")
PY
img() { docker inspect -f '{{.Image}}' "$(cid web)"; }
name() { docker image inspect -f '{{.Id}}' onenassmoke-web; }
i1=$(img); n1=$(name); inode=$(stat -c %i .env)
is "$(refresh)" done "refresh finished ($(tail -5 state/system-refresh.log 2>/dev/null))"
i2=$(img); [ "$i1" != "$i2" ] || { echo "FAILED: the web container still has the old image"; exit 1; }
grep -q '^SYSTEM_DATE=20' .env; is "$(stat -c %i .env)" "$inode" ".env is still the same file"; grep -q '^DB_PASSWORD=' .env
docker image inspect "$n1" >/dev/null 2>&1 && { echo "FAILED: the old image was left behind"; exit 1; }
is "$(docker images -q --filter reference='*:before-refresh')" "" "no leftover names"; n2=$(name)
[ -s state/system-refreshed ]; d1=$(sed -n 's/^SYSTEM_DATE=//p' .env)
echo "== one whose tools don't work changes nothing"
sed -i 's/^WORKDIR \/app$/RUN rm -f \/usr\/bin\/ffmpeg\nWORKDIR \/app/' app/Dockerfile
is "$(refresh)" failed "a broken image is refused"
grep -q "FAIL Video" state/system-refresh.log
is "$(img)" "$i2" "web kept its image"; is "$(sed -n 's/^SYSTEM_DATE=//p' .env)" "$d1" "the date went back"
is "$(name)" "$n2" "the name points to the working image again ($(tail -12 state/system-refresh.log))"
docker compose exec -T web python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health')"
echo "update smoke test: ok"
