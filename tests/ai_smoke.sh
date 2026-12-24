#!/bin/bash
# With real Docker (CI): the AI add-on's own container, turned on with one click, started by the updater the
# way a NAS does; its model is downloaded and reads a bill. Prints what it needs in memory and downloads.
# Works in a temporary copy. Usage: bash tests/ai_smoke.sh   (from the repository; downloads about 8 GB)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/onenasai"; P=onenasai
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups "$T/nas/Bills"
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"; echo "APPDATA=$T"; echo "ONENAS_FOLDER=$P"; echo "COMPOSE_PROJECT_NAME=$P"
  echo "NAS_ROOT=$T/nas"; echo "VOLUME_ROOT=$T/nas"; echo "ONENAS_PORT=8499"
  echo "ONENAS_ADDONS_SRC=/state/src"                                # this checkout's add-ons, not GitHub's
} > .env
cp -r addons state/src
sh scripts/upgrade-env.sh .
touch state/system-refresh-off        # not the monthly refresh in the middle of this (it runs at 4 in the morning, UTC here)
finish() {
  code=$?
  if [ $code -ne 0 ]; then docker compose ps -a || true; tail -40 state/update.log || true; docker compose logs --tail 60 web worker || true; docker logs --tail 60 "$(docker ps -aqf name=ai-ollama)" || true; fi
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  exit $code
}
trap finish EXIT
no() { echo "FAILED: $1"; exit 1; }
J="$T/jar"; U=http://127.0.0.1:8499
A() { curl -sS -b "$J" -c "$J" -H "Origin: $U" -H "Content-Type: application/json" "$@"; }
sql() { docker compose exec -T db psql -U onenas -d onenas -Atc "$1"; }

cat > "$T/nas/Bills/scan0012.txt" <<'X'
PIEDMONT POWER & LIGHT
Account 4471-0098-22      Statement date March 4, 2026
Service address: 12 Quail Hollow Rd
Previous balance $138.12   Payment received Feb 20 -$138.12
Energy charge 1,012 kWh   $121.44    Taxes and fees $20.16
Total amount due $141.60
Payment due by March 27, 2026. Late payments are charged 1.5%.
X
docker compose up -d --build --wait --wait-timeout 300 db web updater
docker compose up -d worker
for _ in $(seq 1 60); do curl -sf $U/api/health >/dev/null && break; sleep 2; done
A $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null || no "couldn't set a password"
read_by() { sql "SELECT read_by FROM items WHERE name = 'scan0012.txt'"; }
echo "== without an AI, rules read it"
for _ in $(seq 1 60); do [ "$(read_by)" = rules ] && break; sleep 3; done
[ "$(read_by)" = rules ] || no "not read by rules: $(sql "SELECT name, status, error, read_by FROM items")"
sql "SELECT doc_type, correspondent, amount, doc_date, expires, summary FROM items WHERE name = 'scan0012.txt'"

echo "== one click"
A -X POST $U/api/addons/ai | jq -e '.addons[] | select(.id == "ai") | .running' >/dev/null || no "the add-on didn't start"
A $U/api/ai/local -d '{"on": true}' | jq -c .local
s=$(date +%s); step=""
for _ in $(seq 1 500); do
  l=$(A $U/api/ai | jq -c .local); n=$(jq -r .step <<<"$l")
  [ "$n" != "$step" ] && { echo "$(( $(date +%s) - s )) s: $l"; step=$n; }
  [ "$n" = ready ] && break; [ "$n" = error ] && no "$l"; sleep 3
done
[ "$step" = ready ] || no "never ready: $l"
C=$(docker ps -qf name=ai-ollama)
docker image ls --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep ollama; docker exec "$C" ollama list
[ -z "$(docker port "$C")" ] || no "it's open to the network"
echo "== the AI reads it again"
s=$(date +%s); top=0
for _ in $(seq 1 400); do
  m=$(docker stats --no-stream --format '{{.MemUsage}}' "$C"); echo "$m" >> "$T/mem"
  [ "$(read_by)" = ai ] && break; sleep 1
done
[ "$(read_by)" = ai ] || no "the AI didn't read it: $(sql "SELECT name, status, error, read_by FROM items")"
echo "in $(( $(date +%s) - s )) s; memory: $(sort -u "$T/mem" | tail -3 | tr '\n' ' ')"; free -m | head -2; docker exec "$C" ollama ps
sql "SELECT doc_type, correspondent, amount, doc_date, expires, summary FROM items WHERE name = 'scan0012.txt'"
[ "$(sql "SELECT amount, doc_date, expires, embedding IS NOT NULL FROM items WHERE name = 'scan0012.txt'")" = "141.60|2026-03-04|2026-03-27|t" ] || no "it read it wrong"
t=$(sql "SELECT value FROM state WHERE key = 'ai_threads'"); echo "threads: $t ($(nproc) here)"
jq -e '.for and (.error | not)' <<<"$t" >/dev/null || no "the AI's threads weren't measured"
# This machine has too few cores to choose between, so: does Ollama do as it's told? One thread has to be slower
docker compose exec -T worker python - <<'X' || no "the number of threads makes no difference"
import sys
from onenas import addons, config, db
with db.connect() as c:
    config.refresh(c); addons.load_installed(c)
from addon_ai import local
local._time(None)
own, one = local._time(None), local._time(1)
print(f"seconds a file: {own:.0f} left alone, {one:.0f} with one thread")
sys.exit(0 if one > own * 1.2 else 1)
X
A $U/api/ask -d '{"messages": [{"role": "user", "content": "How much was the March power bill?"}]}' | tee "$T/ask" | head -c 600; echo
grep -q "141.60" "$T/ask" || no "Ask didn't find it"
A -X POST $U/api/selfcheck/ai | jq -c '{state, said}'
echo "== off again"
A $U/api/ai/local -d '{"on": false}' | jq -c .local
for _ in $(seq 1 40); do [ -z "$(docker ps -aqf name=ai-ollama)" ] && break; sleep 3; done
[ -z "$(docker ps -aqf name=ai-ollama)" ] || no "its container is still there"
echo "All good"
