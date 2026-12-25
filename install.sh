#!/usr/bin/env bash
# OneNAS installer. Run it ON your NAS (or any Linux machine with Docker), as root:
#
#   curl -fsSL https://raw.githubusercontent.com/willy9e/onenas/main/install.sh -o install.sh
#   sudo bash install.sh
#
# Works on Synology, UGREEN, QNAP, Unraid, TrueNAS SCALE, Asustor, TerraMaster and plain Linux.
# Safe to run again at any time: it updates the code and keeps your settings, database and index.
# Answers can be given ahead of time as environment variables (NAS_ROOT, APPDATA, ONENAS_PORT, …);
# NONINTERACTIVE=1 accepts every default.
set -euo pipefail

REPO="${ONENAS_REPO:-willy9e/onenas}"
BRANCH="${ONENAS_BRANCH:-main}"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
die() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
ask() { # ask VAR "Question" default
  local var="$1" q="$2" def="$3" ans
  if [ -n "${!var:-}" ]; then return; fi
  if [ "${NONINTERACTIVE:-}" = "1" ] || { [ ! -t 0 ] && [ ! -r /dev/tty ]; }; then printf -v "$var" '%s' "$def"; return; fi
  read -r -p "$q [$def]: " ans </dev/tty || true
  printf -v "$var" '%s' "${ans:-$def}"
}
envget() { [ -f "$2" ] && sed -n "s/^$1=//p" "$2" | tail -1 || true; }
setkv() { # setkv KEY VALUE FILE
  local esc; esc=$(printf '%s' "$2" | sed 's/[|&\\]/\\&/g')
  if grep -q "^$1=" "$3"; then T=$(mktemp); sed "s|^$1=.*|$1=$esc|" "$3" > "$T" && cat "$T" > "$3"; rm -f "$T"; else printf '%s=%s\n' "$1" "$2" >> "$3"; fi
}
fetch() { if command -v curl >/dev/null 2>&1; then curl -fsSL "$1"; else wget -qO- "$1"; fi; }

[ "$(id -u)" = "0" ] || die "Please run as root:  sudo bash install.sh"

# ---------------------------------------------------------------- Docker
command -v docker >/dev/null 2>&1 || die "Docker isn't installed. Install your NAS's Docker / Container Manager app first."
if docker compose version >/dev/null 2>&1; then DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then DC="docker-compose"
else die "Docker Compose wasn't found. Update your NAS's Docker app (Compose v2 is included in current versions)."; fi
docker info >/dev/null 2>&1 || die "Docker is installed but not running."

# ---------------------------------------------------------------- where things go
if [ -f /etc/synoinfo.conf ]; then PLATFORM="Synology"; DEF_APP=/volume1/docker
elif [ -d /share/Container ] || [ -d /share/CACHEDEV1_DATA ]; then PLATFORM="QNAP"; DEF_APP=/share/Container
elif [ -d /mnt/user/appdata ]; then PLATFORM="Unraid"; DEF_APP=/mnt/user/appdata
elif [ -d /volume1 ]; then PLATFORM="NAS (/volume1)"; DEF_APP=/volume1/docker
elif command -v midclt >/dev/null 2>&1; then PLATFORM="TrueNAS"; DEF_APP=$(ls -d /mnt/*/apps 2>/dev/null | head -1); DEF_APP=${DEF_APP:-/mnt/apps}
else PLATFORM="Linux"; DEF_APP=/opt; fi
bold "OneNAS installer ($PLATFORM)"

ask APPDATA "Folder for app data (OneNAS's database and settings go in an onenas folder inside it)" "$DEF_APP"
ONENAS_FOLDER=onenas
DIR="$APPDATA/$ONENAS_FOLDER"
ENVF="$DIR/.env"
[ -f "$ENVF" ] && bold "Existing install found at $DIR: updating it (settings and index are kept)."

DEF_ROOT=$(envget NAS_ROOT "$ENVF")
if [ -z "$DEF_ROOT" ]; then
  for d in /volume1/homes /volume1 /share/homes /mnt/user /mnt /srv /home; do [ -d "$d" ] && { DEF_ROOT=$d; break; }; done
fi
echo
echo "OneNAS needs one folder to organize. It reads everything inside it, and moves files only"
echo "when you approve a suggestion. Pick your main share or home folder (you can skip subfolders later)."
ask NAS_ROOT "Folder to organize" "${DEF_ROOT:-/}"
# In a container (onenas-install.yml) only the volumes listed there are the NAS's own. Anything else
# would be written inside this container and lost with it.
if [ -f /.dockerenv ]; then
  for d in "$APPDATA" "$NAS_ROOT"; do
    on=$(df -P "$d" 2>/dev/null | awk 'NR==2{print $6}') || true
    if [ -z "$on" ] || [ "$on" = / ]; then
      die "$d isn't there. Check how it's spelled, that the folder exists on the NAS, and that its volume is listed under volumes: in the YAML."
    fi
  done
fi
[ -d "$NAS_ROOT" ] || die "$NAS_ROOT doesn't exist."
ask ONENAS_PORT "Port for the web page" "$( { envget ONENAS_PORT "$ENVF"; envget HUB_PORT "$ENVF"; } | grep . | head -1 || echo 8484)"   # HUB_PORT: before 0.1.0

# The volume that folder lives on, for Analytics (read-only, sizes and dates only)
DEF_VOL=$(df -P "$NAS_ROOT" 2>/dev/null | awk 'NR==2{print $6}')
[ -n "$DEF_VOL" ] || DEF_VOL=/
VOLUME_ROOT="${VOLUME_ROOT:-$(envget VOLUME_ROOT "$ENVF" | grep . || echo "$DEF_VOL")}"
TZ_DEF=$(envget TZ "$ENVF")
[ -n "$TZ_DEF" ] || TZ_DEF=$( (cat /etc/timezone 2>/dev/null || readlink /etc/localtime 2>/dev/null | sed 's|.*/zoneinfo/||') | head -1) || true      # a system without either is UTC
TZ="${TZ:-${TZ_DEF:-UTC}}"

# ---------------------------------------------------------------- code
say "Downloading OneNAS ($REPO, $BRANCH)"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fetch "https://codeload.github.com/$REPO/tar.gz/refs/heads/$BRANCH" | tar -xz --strip-components=1 -C "$TMP" \
  || die "Couldn't download OneNAS from GitHub."
mkdir -p "$DIR"
# Replace the code, so files removed from OneNAS don't linger. Your settings (.env), database,
# cache, state, a docker-compose.override.yml and the updater's git folder are kept. Only done
# in a folder that is clearly a OneNAS install, never anything else that happens to be there.
if [ -f "$DIR/docker-compose.yml" ] && [ -d "$DIR/app" ]; then
  find "$DIR" -mindepth 1 -maxdepth 1 ! -name .env ! -name postgres ! -name cache ! -name state \
    ! -name .git ! -name docker-compose.override.yml ! -name backups -exec rm -rf {} +
fi
cp -R "$TMP/." "$DIR/"
echo "Version: $(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$DIR/app/onenas/__init__.py")"

# ---------------------------------------------------------------- settings
if [ ! -f "$ENVF" ]; then
  cp "$DIR/.env.example" "$ENVF"
  mkdir -p "$DIR/state"; date -u +%s > "$DIR/state/system-refreshed"      # built fresh today: the monthly refresh counts from here
  setkv DB_PASSWORD "$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')" "$ENVF"   # only on first install
fi
chmod 600 "$ENVF"
setkv NAS_ROOT "$NAS_ROOT" "$ENVF"
setkv APPDATA "$APPDATA" "$ENVF"
setkv ONENAS_PORT "$ONENAS_PORT" "$ENVF"
setkv VOLUME_ROOT "$VOLUME_ROOT" "$ENVF"
setkv TZ "$TZ" "$ENVF"
setkv ONENAS_FOLDER "$ONENAS_FOLDER" "$ENVF"
setkv COMPOSE_PROJECT_NAME "$ONENAS_FOLDER" "$ENVF"
sh "$DIR/scripts/upgrade-env.sh" "$DIR"   # older .env files and databases; BACKUP_DIR
mkdir -p "$DIR/postgres" "$DIR/cache" "$DIR/state" "$(envget BACKUP_DIR "$ENVF")"
# Running as the share's owner (PUID/PGID in .env): let that user write OneNAS's cache and state
PUID=$(envget PUID "$ENVF"); PGID=$(envget PGID "$ENVF")
if [ -n "$PUID" ]; then chown -R "$PUID:${PGID:-$PUID}" "$DIR/cache" "$DIR/state"; fi

# ---------------------------------------------------------------- start
say "Building and starting (the first build takes 5-15 minutes on a NAS)"
(cd "$DIR" && $DC up -d --build)

say "Waiting for OneNAS to answer"
for _ in $(seq 1 90); do
  if fetch "http://127.0.0.1:$ONENAS_PORT/api/health" >/dev/null 2>&1; then OK=1; break; fi
  sleep 2
done
IP=$(hostname -I 2>/dev/null | awk '{print $1}') || true      # not every system's hostname knows -I
[ -n "$IP" ] || IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}') || true
if [ "${OK:-}" = "1" ]; then
  bold "OneNAS is running."
  echo
  echo "  Open  http://${IP:-your-nas}:$ONENAS_PORT  in a browser. A short setup wizard connects the AI,"
  echo "  Immich and anything else you want. Updates install from Settings > Updates after this."
else
  echo "OneNAS didn't answer yet. Check the logs with:  cd \"$DIR\" && $DC logs --tail 50 web"
fi
