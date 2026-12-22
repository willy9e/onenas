#!/bin/sh
# Brings an older OneNAS .env up to date. install.sh and the updater run it before every
# (re)build, so it must be safe to run again and again. Usage: sh upgrade-env.sh /path/to/onenas
#
# - Settings named HUB_* before 0.1.0 are renamed to ONENAS_* (same value).
# - The database: new installs create one called "onenas". An install whose database already
#   exists keeps the name it was created with ("hub"), because Postgres only reads the name
#   from docker-compose the first time it starts. Without this, an update couldn't connect.
# - BACKUP_DIR is written out in full (APPDATA/onenas/backups unless it's set). docker-compose
#   paths must be absolute: the in-app updater runs compose from inside its own container, where
#   a relative path would point somewhere else on the NAS.
# - Run by the in-app updater of an install from before 0.2.0, it also starts the backup
#   service, which that updater doesn't know about.
set -eu
DIR=${1:-.}
ENVF="$DIR/.env"
[ -f "$ENVF" ] || exit 0

has() { grep -q "^$1=" "$ENVF"; }
get() { sed -n "s/^$1=//p" "$ENVF" | tail -1; }
add() { printf '%s=%s\n' "$1" "$2" >> "$ENVF"; }

for k in PORT BIND FOLDER URL; do
  if has "HUB_$k"; then
    has "ONENAS_$k" || add "ONENAS_$k" "$(get "HUB_$k")"
    sed -i "/^HUB_$k=/d" "$ENVF"
  fi
done

if ! has DB_USER && ! has DB_NAME; then
  if [ -f "$DIR/postgres/PG_VERSION" ]; then
    add DB_USER hub   # the database was made before 0.1.0: keep its name
    add DB_NAME hub
  else
    add DB_USER onenas
    add DB_NAME onenas
  fi
fi

APPDATA_V=$(get APPDATA)
if ! has BACKUP_DIR && [ -n "$APPDATA_V" ]; then
  FOLDER=$(get ONENAS_FOLDER); add BACKUP_DIR "$APPDATA_V/${FOLDER:-onenas}/backups"
fi

# The volumes besides the main folder (Settings → Drives & folders) are mounted from
# state/drives.compose.yml, which the updater writes. COMPOSE_FILE makes every `docker compose`
# in this folder read it (and docker-compose.override.yml, if you have one). A COMPOSE_FILE you
# set yourself, not starting with docker-compose.yml, is left alone.
mkdir -p "$DIR/state"
[ -f "$DIR/state/drives.compose.yml" ] || printf '{"services": {}}\n' > "$DIR/state/drives.compose.yml"
# Add-ons' own containers (the updater writes it: addons_apply in updater/updater.sh)
[ -f "$DIR/state/addons.compose.yml" ] || printf '{"services": {}}\n' > "$DIR/state/addons.compose.yml"
CF="docker-compose.yml"
[ -f "$DIR/docker-compose.override.yml" ] && CF="$CF:docker-compose.override.yml"
CF="$CF:state/drives.compose.yml:state/addons.compose.yml"
if ! has COMPOSE_FILE; then add COMPOSE_FILE "$CF"
elif get COMPOSE_FILE | grep -q '^docker-compose.yml'; then sed -i "s|^COMPOSE_FILE=.*|COMPOSE_FILE=$CF|" "$ENVF"
fi

# Inside the updater container (OneNAS's folder is mounted at /app, with Docker's socket)
if [ "$DIR" = /app ] && [ -S /var/run/docker.sock ] && command -v docker >/dev/null 2>&1; then
  (cd "$DIR" && docker compose up -d --build --no-deps backup health) || echo "Couldn't start the backup or drive health service; run install.sh to start them."
fi
