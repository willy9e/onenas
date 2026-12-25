#!/bin/bash
# With real Docker (CI): onenas-install.yml, with its marked lines filled in the way a person would,
# installs OneNAS and it answers; started again it keeps the settings; a wrong folder is refused.
# Installs REPO's BRANCH from GitHub, so the branch has to be pushed.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
REPO=${REPO:-willy9e/onenas}; BRANCH=${BRANCH:-main}
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); mkdir -p "$T/docker" "$T/files"; echo hello > "$T/files/note.txt"
D="$T/docker/onenas"; Y="$T/onenas-install.yml"

finish() {
  code=$?
  if [ $code -ne 0 ] && [ -f "$D/docker-compose.yml" ]; then (cd "$D" && docker compose ps -a && docker compose logs --tail 30) || true; fi
  docker compose -f "$Y" down >/dev/null 2>&1 || true
  [ ! -f "$D/docker-compose.yml" ] || (cd "$D" && sudo docker compose down -v >/dev/null 2>&1) || true
  exit $code
}
trap finish EXIT

sed -e "s|NAS_ROOT: /volume1/your-folder |NAS_ROOT: $T/files |" -e "s|APPDATA: /volume1/docker |APPDATA: $T/docker |" \
    -e "s|- /volume1:/volume1|- $T:$T|" -e 's|ONENAS_PORT: "8484"|ONENAS_PORT: "8499"|' \
    -e "s|willy9e/onenas/main/install.sh|$REPO/$BRANCH/install.sh|" \
    -e "s|^\( *\)NONINTERACTIVE: .*|&\n\1ONENAS_REPO: $REPO\n\1ONENAS_BRANCH: $BRANCH|" "$ROOT/onenas-install.yml" > "$Y"
install() { docker compose -f "$1" up --abort-on-container-exit --exit-code-from install; }

echo "== a folder that isn't there is refused, and nothing is installed"
sed "s|NAS_ROOT: .*|NAS_ROOT: $T/filse|" "$Y" > "$T/typo.yml"
if install "$T/typo.yml"; then echo "FAILED: installed with a folder that doesn't exist"; exit 1; fi
# /opt exists inside the container, but it isn't the NAS's
sed "s|APPDATA: .*|APPDATA: /opt|" "$Y" > "$T/unmounted.yml"
if install "$T/unmounted.yml"; then echo "FAILED: installed inside the container"; exit 1; fi
[ ! -e "$D" ] || { echo "FAILED: something was installed"; exit 1; }

echo "== it installs, and OneNAS answers"
install "$Y"
curl -fsS http://127.0.0.1:8499/api/health
before=$(sudo sed -n 's/^DB_PASSWORD=//p' "$D/.env"); [ -n "$before" ]

echo "== started again, it keeps the settings"
install "$Y"
curl -fsS http://127.0.0.1:8499/api/health
[ "$(sudo sed -n 's/^DB_PASSWORD=//p' "$D/.env")" = "$before" ] || { echo "FAILED: the password changed"; exit 1; }
echo "== all good"
