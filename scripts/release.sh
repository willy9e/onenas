#!/bin/bash
# Prepare a release: bump the version, date the changelog, and push a release branch for a PR.
#   bash scripts/release.sh 0.3.1 "short summary of what's new"
#
# main is protected, so a release goes in like any other change: through a pull request that
# CI has checked. After it merges, CI tags vX.Y.Z on main (add-ons are downloaded from that tag);
# publish release notes on GitHub from CHANGELOG.md if you like. Installs see the new version
# within a few hours.
set -euo pipefail
V="${1:?usage: scripts/release.sh 0.3.1 \"short summary\"}"
SUMMARY="${2:?usage: scripts/release.sh 0.3.1 \"short summary\"}"
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version must look like 0.3.1"; exit 1; }
cd "$(git rev-parse --show-toplevel)"
[ -z "$(git status --porcelain)" ] || { echo "Commit or stash your changes first."; exit 1; }
git rev-parse -q --verify "v$V" >/dev/null && { echo "v$V already exists."; exit 1; }
grep -q '^## Unreleased' CHANGELOG.md || { echo "CHANGELOG.md has no '## Unreleased' section."; exit 1; }
# Nothing under "## Unreleased" means there's nothing to release
awk '/^## Unreleased/{f=1;next} /^## /{exit} f && /[^[:space:]]/{n++} END{exit !n}' CHANGELOG.md \
  || { echo "Nothing under '## Unreleased' in CHANGELOG.md yet."; exit 1; }

git switch -c "release/v$V"
perl -pi -e "s/^__version__ = \".*\"/__version__ = \"$V\"/" app/onenas/__init__.py
perl -0pi -e "s/## Unreleased\n/## Unreleased\n\n## $V - $(date +%F)\n/" CHANGELOG.md
python3 scripts/build_addons.py >/dev/null      # the add-ons carry the version they're for
git add -A addons
git commit -qam "v$V: $SUMMARY"
git push -u origin "release/v$V"
echo
echo "Pushed release/v$V. Open a pull request for it. Once CI passes and it's merged, CI tags v$V"
echo "on main (add-ons download from that tag); release notes are the $V section of CHANGELOG.md."
