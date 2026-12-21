#!/bin/sh
# errors for one module, each with ~110 chars of the line around the column
npx tsc --noEmit -p . 2>&1 | /usr/bin/grep "^src/$1.ts(" | while IFS= read -r l; do
  ln=$(echo "$l" | sed -E 's/^[^(]*\(([0-9]+),([0-9]+)\).*/\1/'); col=$(echo "$l" | sed -E 's/^[^(]*\(([0-9]+),([0-9]+)\).*/\2/')
  msg=$(echo "$l" | sed -E 's/^[^:]*: error (TS[0-9]+): /\1 /' | cut -c1-110)
  s=$((col>50 ? col-50 : 1))
  echo "$ln:$col $msg"; echo "      | $(sed -n ${ln}p src/$1.ts | cut -c$s-$((s+120)))"
done
