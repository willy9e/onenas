#!/bin/bash
# errs.sh <module> : tsc errors for src/<module>.ts with the source line under each
cd "$(dirname "$0")/.." && npx tsc --noEmit -p . 2>&1 | grep "^src/$1\.ts" | while IFS= read -r l; do
  n=$(echo "$l" | sed -E 's/^[^(]+\(([0-9]+),([0-9]+)\).*/\1/'); c=$(echo "$l" | sed -E 's/^[^(]+\(([0-9]+),([0-9]+)\).*/\2/')
  echo "$n:$c $(echo "$l" | sed -E 's/^[^:]+: error //' | cut -c1-150)"
done
