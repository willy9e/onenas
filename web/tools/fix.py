"""fix.py <edits.py>: apply exact-text replacements listed in an edits file.

The edits file defines FIXES = {"src/x.ts": [(old, new), ...], ...}. Each old text must be present."""
import runpy
import sys

fixes = runpy.run_path(sys.argv[1])["FIXES"]
for path, pairs in fixes.items():
    s = open(path).read()
    for old, new in pairs:
        if old not in s:
            sys.exit(f"{path}: not found: {old[:120]}")
        s = s.replace(old, new, 1)
    open(path, "w").write(s)
print("ok")
