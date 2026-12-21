#!/bin/sh
# OneNAS updater. Waits for an update request from the web UI (a file in /state), then
# fetches that exact commit from GitHub into /app (OneNAS's folder on the NAS) and
# rebuilds the web + worker containers. Your .env, database, cache and state are untracked
# by git and never touched. If the rebuild fails it rolls back to the previous version.
APP=${APP:-/app}
ST=${ST:-/state}
GIT_BASE=${GIT_BASE:-https://github.com}   # overridable for tests
# The only place updates may come from, from .env (never from the web page, which only asks
# for a version of this repo: anyone who could pick the repo could install their own code).
ALLOWED_REPO=${UPDATE_REPO:-willy9e/onenas}
ALLOWED_BRANCH=${UPDATE_BRANCH:-main}
mkdir -p "$ST"
git config --global --add safe.directory "$APP"

status() { jq -n --arg s "$1" --arg t "${TAG:-}" --arg m "$2" --arg at "$(date -u +%FT%TZ)" \
  '{state:$s, tag:$t, message:$m, at:$at}' > "$ST/update-status.json.tmp" && mv "$ST/update-status.json.tmp" "$ST/update-status.json"; }
log() { echo "$(date -u +%FT%TZ) $*" >> "$ST/update.log"; }
rebuild() { cd "$APP" && { [ ! -f scripts/upgrade-env.sh ] || sh scripts/upgrade-env.sh "$APP" >> "$ST/update.log" 2>&1; } && docker compose up -d --build --no-deps web worker intake backup health >> "$ST/update.log" 2>&1; }

ONCE=${ONCE:-}
while true; do
  date -u +%s > "$ST/updater-alive"
  if [ -f "$ST/update-request.json" ]; then
    REQ=$(cat "$ST/update-request.json"); rm -f "$ST/update-request.json"
    TAG=$(echo "$REQ" | jq -r '.tag // ""'); SHA=$(echo "$REQ" | jq -r '.sha // ""')
    REPO=$(echo "$REQ" | jq -r '.repo // ""'); BRANCH=$(echo "$REQ" | jq -r '.branch // "main"')
    TOKEN=$(echo "$REQ" | jq -r '.token // ""'); REQ=""
    : > "$ST/update.log"
    if ! echo "$SHA" | grep -Eq '^[0-9a-f]{40}$' || ! echo "$REPO" | grep -Eq '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'; then
      status failed "Bad update request"; continue
    fi
    if [ "$REPO" != "$ALLOWED_REPO" ] || [ "$BRANCH" != "$ALLOWED_BRANCH" ] || \
       ! echo "$BRANCH" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$'; then
      log "Refused an update from $REPO@$BRANCH (only $ALLOWED_REPO@$ALLOWED_BRANCH is allowed, set in .env)"
      status failed "Refused: updates only come from $ALLOWED_REPO ($ALLOWED_BRANCH), which is set in .env on the NAS"; continue
    fi
    status running "Downloading $TAG"
    log "Updating to $TAG ($SHA) from $REPO@$BRANCH"
    cd "$APP" || { status failed "OneNAS folder not mounted"; continue; }
    [ -d .git ] || git init -q
    PREV=$(git rev-parse -q --verify HEAD 2>/dev/null || true)
    if [ -n "$TOKEN" ]; then
      B64=$(printf 'x-access-token:%s' "$TOKEN" | base64 | tr -d '\n')
      set -- -c "http.extraHeader=Authorization: Basic $B64"
    else
      set --
    fi
    TOKEN=""; B64=""
    if ! git "$@" fetch -q "$GIT_BASE/$REPO.git" "$BRANCH" >> "$ST/update.log" 2>&1; then
      status failed "Couldn't download from GitHub (check the token in Settings > Updates)"; continue
    fi
    set --
    if ! git cat-file -e "$SHA^{commit}" 2>/dev/null; then
      status failed "That version isn't on $BRANCH any more. Check for updates again."; continue
    fi
    git reset -q --hard "$SHA" >> "$ST/update.log" 2>&1 || { status failed "Couldn't unpack $TAG"; continue; }
    echo "$TAG" > "$ST/deployed-version"
    status running "Rebuilding OneNAS $TAG (a few minutes)"
    if rebuild; then
      log "Done"; status done "Updated to $TAG"
    elif [ -n "$PREV" ]; then
      log "Rebuild failed, rolling back to $PREV"
      git reset -q --hard "$PREV" && rebuild
      status failed "The new version didn't build, so OneNAS went back to the previous one. Details are in the log."
    else
      status failed "The new version didn't build. Details are in the log."
    fi
  fi
  [ -n "$ONCE" ] && exit 0
  sleep 5
done
