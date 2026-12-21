#!/bin/bash
# Cut a release: bump the version, date the changelog, commit, tag, push.
#   bash scripts/release.sh 0.3.1
set -euo pipefail
V="${1:?usage: scripts/release.sh 0.3.1}"
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version must look like 0.3.1"; exit 1; }
cd "$(git rev-parse --show-toplevel)"
[ -z "$(git status --porcelain)" ] || { echo "Commit or stash your changes first."; exit 1; }
git rev-parse -q --verify "v$V" >/dev/null && { echo "v$V already exists."; exit 1; }
perl -pi -e "s/^__version__ = \".*\"/__version__ = \"$V\"/" app/onenas/__init__.py
perl -0pi -e "s/## Unreleased\n/## Unreleased\n\n## $V - $(date +%F)\n/" CHANGELOG.md
git commit -qam "Release v$V"
git tag -a "v$V" -m "v$V"
git push && git push --tags
echo "Released v$V. Installs show an Update button in OneNAS within a few hours (or Settings > Updates > Check now)."
