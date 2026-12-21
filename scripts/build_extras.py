"""Write each extra's extra.json and plugins/index.json: what OneNAS downloads to add an extra.

    python3 scripts/build_extras.py          # after changing an extra (and after building its web.js)
    python3 scripts/build_extras.py --check  # CI: fails if they're out of date

An extra's files are its Python package (extra_<id>/, without tests or caches) and its built
web.js. extra.json lists each file's SHA-256 and is itself listed, by SHA-256, in index.json, so a
NAS can check everything it downloads. Both carry OneNAS's version: a NAS only adds the extras
made for its own version.
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = os.path.join(ROOT, "plugins")


def version():
    src = open(os.path.join(ROOT, "app", "onenas", "__init__.py")).read()
    return re.search(r'__version__ = "([^"]+)"', src).group(1)


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def files_of(xid):
    base = os.path.join(PLUGINS, xid)
    out = {}
    for dirpath, dirs, names in os.walk(os.path.join(base, f"extra_{xid}")):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for n in sorted(names):
            if n.endswith((".py", ".sql", ".json")):
                full = os.path.join(dirpath, n)
                out[os.path.relpath(full, base).replace(os.sep, "/")] = sha(full)
    if os.path.exists(os.path.join(base, "web.js")):
        out["web.js"] = sha(os.path.join(base, "web.js"))
    return out


def render():
    v = version()
    texts, index = {}, {"version": v, "extras": []}
    for xid in sorted(os.listdir(PLUGINS)):
        about = os.path.join(PLUGINS, xid, "about.json")
        if not os.path.exists(about):
            continue
        a = json.load(open(about))
        man = {"id": xid, "version": v, **{k: a[k] for k in ("name", "icon", "summary", "description")}, "files": files_of(xid)}
        text = json.dumps(man, indent=2) + "\n"
        texts[os.path.join(PLUGINS, xid, "extra.json")] = text
        index["extras"].append({"id": xid, **{k: a[k] for k in ("name", "icon", "summary", "description")},
                                "sha256": hashlib.sha256(text.encode()).hexdigest()})
    texts[os.path.join(PLUGINS, "index.json")] = json.dumps(index, indent=2) + "\n"
    return texts


if __name__ == "__main__":
    stale = []
    for path, text in render().items():
        have = open(path).read() if os.path.exists(path) else None
        if have != text:
            stale.append(os.path.relpath(path, ROOT))
            if "--check" not in sys.argv:
                with open(path, "w") as f:
                    f.write(text)
    if "--check" in sys.argv and stale:
        sys.exit("Out of date (run: cd app/web && node build.mjs; python3 scripts/build_extras.py): " + ", ".join(stale))
    print("\n".join(f"wrote {p}" for p in stale) or "up to date")
