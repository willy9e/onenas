#!/bin/bash
# With real Docker (CI): the Remote access add-on's containers, started by the updater the way a NAS does.
# Tailscale signs in to a Headscale server of our own (no account needed) and a second machine opens
# OneNAS through it; Cloudflare's and Pangolin's connectors start and say they can't connect (made-up tokens).
# Works in a temporary copy. Usage: bash tests/remote_smoke.sh   (from the repository)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/onenasremote"; P=onenasremote
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups "$T/nas"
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
  if [ $code -ne 0 ]; then
    docker compose exec -T db psql -U onenas -d onenas -c "SELECT kind, detail, ip FROM activity ORDER BY id DESC LIMIT 8" || true
    docker compose ps -a || true; tail -40 state/update.log || true
    docker compose logs --tail 60 web || true
    for c in $(docker ps -aq --filter name=remote-) ; do docker logs --tail 40 "$c" || true; done
  fi
  docker rm -f hs phone >/dev/null 2>&1 || true
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  exit $code
}
trap finish EXIT
no() { echo "FAILED: $1"; exit 1; }
J="$T/jar"; A() { curl -sS -b "$J" -c "$J" -H "Origin: http://127.0.0.1:8499" -H "Content-Type: application/json" "$@"; }
U=http://127.0.0.1:8499
way() { A $U/api/remote | jq -c --arg k "$1" '.ways[] | select(.kind == $k)'; }
until_step() {   # until_step <way> <step> <tries>
  for _ in $(seq 1 "$3"); do w=$(way "$1"); [ "$(jq -r .step <<<"$w")" = "$2" ] && return 0; sleep 3; done
  no "$1 didn't get to '$2': $w"
}

docker compose up -d --build --wait --wait-timeout 300 db web updater
NET="${P}_default"
for _ in $(seq 1 60); do curl -sf $U/api/health >/dev/null && break; sleep 2; done
A $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null || no "couldn't set a password"
A -X POST $U/api/addons/remote | jq -e '.addons[] | select(.id == "remote") | .running' >/dev/null || no "the add-on didn't start"

echo "== Tailscale signs in"
mkdir "$T/hs"
cat > "$T/hs/config.yaml" <<'E'
server_url: http://hs:8080
listen_addr: 0.0.0.0:8080
noise: { private_key_path: /var/lib/headscale/noise_private.key }
prefixes: { v4: 100.64.0.0/10, v6: "fd7a:115c:a1e0::/48", allocation: sequential }
derp: { server: { enabled: false }, urls: ["https://controlplane.tailscale.com/derpmap/default"], paths: [], auto_update_enabled: false }
disable_check_updates: true
database: { type: sqlite, sqlite: { path: /var/lib/headscale/db.sqlite } }
policy: { mode: file, path: "" }
dns: { magic_dns: true, base_domain: tail.test, override_local_dns: false, nameservers: { global: [] } }
unix_socket: /var/run/headscale/headscale.sock
E
docker run -d --name hs --network "$NET" -v "$T/hs/config.yaml:/etc/headscale/config.yaml:ro" --tmpfs /var/lib/headscale --tmpfs /var/run/headscale headscale/headscale:0.29.9 serve >/dev/null
sleep 5
hs() { docker exec hs headscale "$@"; }
hs users create me >/dev/null
A $U/api/remote/tailscale/on -d '{"server": "http://hs:8080"}' | jq -e .ok >/dev/null || no "couldn't turn Tailscale on"
until_step tailscale signin 60
link=$(way tailscale | jq -r .link); echo "sign-in link: $link"
hs auth register --auth-id "${link##*/}" --user me >/dev/null
until_step tailscale on 20
way tailscale | jq -c '{step, url, https, network, said}'
[ "$(way tailscale | jq -r .url)" = http://onenas.tail.test ] || no "not the address expected"

echo "== another machine on that network opens OneNAS"
key=$(hs preauthkeys create --user 1 --expiration 1h | tail -1)
docker run -d --name phone --network "$NET" tailscale/tailscale:v1.106.6 tailscaled --tun=userspace-networking --state=mem: --outbound-http-proxy-listen=127.0.0.1:1055 >/dev/null
sleep 3
docker exec phone tailscale up --login-server http://hs:8080 --auth-key "$key" --hostname phone --accept-dns=false
ip=$(docker exec phone tailscale ip -4)
phone() { docker exec -e http_proxy=http://127.0.0.1:1055 phone wget -T 20 -O - "$@" 2>&1; }
for _ in $(seq 1 20); do phone http://onenas.tail.test/api/health | grep -q '"ok"' && ok=1 && break; sleep 3; done
[ "${ok:-}" = 1 ] || no "the other machine couldn't open it: $(phone http://onenas.tail.test/api/health)"
# a wrong password from there counts against that machine, not against everyone who comes in this way
docker run --rm --network container:phone "${P}-web" python -c "
import requests
r = requests.post('http://onenas.tail.test/api/login', json={'password': 'wrong wrong wrong'}, proxies={'http': 'http://127.0.0.1:1055'}, timeout=30)
print('a wrong password from there:', r.status_code, r.text[:100])"
from=$(docker compose exec -T db psql -U onenas -d onenas -Atc "SELECT ip FROM activity WHERE kind = 'signin_failed' ORDER BY id DESC LIMIT 1")
[ "$from" = "$ip" ] || no "the wrong password was put down to '$from', not to $ip"
way tailscale | jq -e '.devices[] | select(.name == "phone" and .online)' >/dev/null || no "the phone isn't in the list: $(way tailscale)"
# nothing else of the NAS is there
docker exec phone tailscale ping --c 1 onenas >/dev/null 2>&1 || true
if phone http://onenas.tail.test:5432/ | grep -qi "postgres\|bad request"; then no "the database can be reached"; fi

echo "== the network keeps its state when the container is made again"
docker compose rm -sf remote-tailscale >/dev/null 2>&1; docker compose up -d --no-deps remote-tailscale >/dev/null 2>&1
until_step tailscale on 20

echo "== Cloudflare's and Pangolin's connectors start"
[ "$(A -o /dev/null -w '%{http_code}' $U/api/remote/cloudflare/on -d '{}')" = 409 ] || no "a public way in was allowed without two-step sign-in"
# (two-step sign-in is needed first, so their containers are asked for directly here)
docker compose exec -T web python - <<'PY'
import base64, json, os
for d in ("cloudflare", "pangolin"):
    os.makedirs(f"/state/remote/{d}", exist_ok=True)
token = {"a": "0123456789abcdef0123456789abcdef", "t": "6ff42ae2-765d-4adf-8112-31c55c1551ef", "s": "c2VjcmV0c2VjcmV0c2VjcmV0c2VjcmV0"}
open("/state/remote/cloudflare/token", "w").write(base64.b64encode(json.dumps(token).encode()).decode())
json.dump({"endpoint": "http://hs:8080", "id": "abcdefgh12345", "secret": "abcdefghijklmnopqrstuvwxyz0123456789"}, open("/state/remote/pangolin/site.json", "w"))
json.dump({"ids": ["remote.cloudflare", "remote.pangolin", "remote.tailscale"], "version": "x"}, open("/state/addons-services.json", "w"))
open("/state/addons-request", "w").write("1")
PY
for _ in $(seq 1 60); do [ "$(jq -c . state/addons-applied 2>/dev/null)" = '["remote.cloudflare","remote.pangolin","remote.tailscale"]' ] && break; sleep 3; done
sleep 20
docker compose exec -T web python - <<'PY'
import requests
r = requests.get("http://remote-cloudflare:20241/ready", timeout=5)
assert r.json()["readyConnections"] == 0, r.text
print("cloudflared answers:", r.json(), requests.get("http://remote-cloudflare:20241/config", timeout=5).text[:200])
PY
for k in cloudflare pangolin; do
  c=$(docker compose ps -q "remote-$k"); echo "remote-$k restarts: $(docker inspect -f '{{.RestartCount}}' "$c")"
  docker logs "$c" 2>&1 | grep -i "unknown flag\|unknown command\|permission denied\|read-only file system" && no "$k's connector didn't take its settings"
done
docker logs "$(docker compose ps -q remote-pangolin)" 2>&1 | tail -5

echo "== turned off: signed out, and its container and keys are gone"
A -X POST $U/api/remote/tailscale/off | jq -e .ok >/dev/null || no "couldn't turn it off"
for _ in $(seq 1 30); do [ -z "$(docker compose ps -aq remote-tailscale 2>/dev/null)$(docker ps -aq --filter name=${P}-remote-)" ] && gone=1 && break; sleep 3; done
[ "${gone:-}" = 1 ] || no "a container was left running"
[ ! -e state/remote/tailscale ] || no "its keys were left behind"
echo "remote access smoke test: ok"
