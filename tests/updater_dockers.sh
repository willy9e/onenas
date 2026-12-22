#!/bin/bash
# With real Docker (CI): the updater's own Docker tools against the Docker versions found on NASes
# (Synology and older systems lag years behind). For each one it does what updater.sh does: list and
# measure containers, build with an argument, start, rebuild and replace, then clean up.
# Usage: bash tests/updater_dockers.sh onenas-updater:ci 20.10 24 29
set -euo pipefail
IMG=$1; shift
T=$(mktemp -d); trap 'docker rm -f $(docker ps -aq --filter name=dind-) >/dev/null 2>&1 || true; rm -rf "$T"' EXIT
printf 'FROM alpine:3.24\nARG SYSTEM=0\nRUN echo "$SYSTEM" > /made\nCMD ["sleep","600"]\n' > "$T/Dockerfile"
printf 'name: t\nservices:\n  web:\n    build: { context: ., args: { SYSTEM: "${SYSTEM_DATE:-0}" } }\n    device_cgroup_rules: ["c 226:* rw"]\n    group_add: ["65534"]\n' > "$T/docker-compose.yml"
cat > "$T/do.sh" <<'IN'
set -eu
cd /t; for _ in $(seq 1 40); do docker info >/dev/null 2>&1 && break; sleep 1; done
docker version --format 'tools {{.Client.Version}} with Docker {{.Server.Version}}'
docker compose up -d --build > up.log 2>&1 || { cat up.log; exit 1; }
a=$(docker compose ps -q web); [ "$(docker compose exec -T web cat /made)" = 0 ]
docker inspect -f '{{.Config.Image}}={{.Image}}' "$a"; docker stats --no-stream --format '{{json .}}' | grep -q CPUPerc
docker image inspect "$(docker inspect -f '{{.Image}}' "$a")" --format '{{json .RepoTags}}'
echo SYSTEM_DATE=2026 > .env; docker compose build --pull web >/dev/null 2>&1; docker compose run --rm --no-deps -T web true
docker compose up -d --no-deps web >/dev/null 2>&1; [ "$(docker compose exec -T web cat /made)" = 2026 ]
docker builder prune -f --filter until=720h >/dev/null; docker compose down >/dev/null 2>&1; echo ok
IN
for v in "$@"; do
  echo "== Docker $v"
  docker run -d --privileged --name "dind-$v" -e DOCKER_TLS_CERTDIR= "docker:$v-dind" >/dev/null
  rm -f "$T/.env"
  docker run --rm --network "container:dind-$v" -e DOCKER_HOST=tcp://127.0.0.1:2375 -v "$T:/t" --entrypoint sh "$IMG" /t/do.sh | tee "$T/out"
  grep -qx ok "$T/out" || { echo "FAILED with Docker $v"; exit 1; }
  docker rm -f "dind-$v" >/dev/null
done
