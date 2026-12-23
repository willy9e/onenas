"""The health check of the worker and intake containers (docker-compose.yml): still getting through
their work? They mark a file as they go (tasks.beat); when it's gone stale the updater restarts them."""
import os
import sys
import time

FILE = os.environ.get("ALIVE_FILE", "/tmp/onenas-alive")
STALE = int(os.environ.get("ALIVE_STALE", "2700"))      # one file may take half an hour (a long scan read page by page)

if __name__ == "__main__":
    try:
        age = time.time() - os.stat(FILE).st_mtime
    except OSError:
        sys.exit("not started yet")
    sys.exit(0 if age < STALE else f"nothing done for {age / 60:.0f} minutes")
