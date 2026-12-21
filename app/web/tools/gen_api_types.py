"""Write app/web/src/api-types.ts from the server's response shapes (app/onenas/schemas.py).

The browser code imports these types, so a change to what the server sends shows up as a type error
in every place that reads it. tests/test_schemas.py fails when the file is out of date: run
    python app/web/tools/gen_api_types.py
from the repo root and commit the result.
"""
import os
import sys
import types
import typing

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # app/
OUT = os.path.join(APP, "web", "src", "api-types.ts")


def _is_typeddict(t) -> bool:
    return isinstance(t, type) and hasattr(t, "__total__") and hasattr(t, "__annotations__")


def ts(t) -> str:
    """A Python annotation as TypeScript."""
    origin, args = typing.get_origin(t), typing.get_args(t)
    if t is type(None):
        return "null"
    if t is typing.Any:
        return "unknown"
    if t in (str,):
        return "string"
    if t in (int, float):
        return "number"
    if t is bool:
        return "boolean"
    if _is_typeddict(t):
        USED.add(t)
        return t.__name__
    if origin in (typing.Union, types.UnionType):
        parts = [ts(a) for a in args]
        # null last, the way people write it
        return " | ".join(sorted(dict.fromkeys(parts), key=lambda p: p == "null"))
    if origin is typing.Literal:
        return " | ".join(f'"{a}"' if isinstance(a, str) else str(a) for a in args)
    if origin is list:
        inner = ts(args[0])
        return f"({inner})[]" if " " in inner else f"{inner}[]"
    if origin is tuple:
        return "[" + ", ".join(ts(a) for a in args) + "]"
    if origin is dict:
        return f"Record<{ts(args[0])}, {ts(args[1])}>"
    raise SystemExit(f"no TypeScript for {t!r}")


USED: set[type] = set()      # TypedDicts the rendered types name (an extra's may be the core's)


def render(schemas=None, source="app/onenas/schemas.py") -> str:
    sys.path.insert(0, APP)
    if schemas is None:
        from onenas import schemas
    USED.clear()
    out = [f"// Made by app/web/tools/gen_api_types.py from {source}. Don't edit by hand:",
           "// change schemas.py and run the script. The tests check real replies against the same shapes.", ""]
    body_at = len(out)
    for name, t in vars(schemas).items():
        if not _is_typeddict(t) or t.__module__ != schemas.__name__ or name.startswith("_"):
            continue
        hints = typing.get_type_hints(t)
        doc = (t.__doc__ or "").strip()
        if doc and not doc.startswith(f"{name}("):
            out.append(f"/** {' '.join(doc.split())} */")
        out.append(f"export interface {name} {{")
        for field, ft in hints.items():
            opt = "?" if field in t.__optional_keys__ else ""
            out.append(f"  {field}{opt}: {ts(ft)};")
        out += ["}", ""]
    core = sorted(t.__name__ for t in USED if t.__module__ != schemas.__name__)
    if core:
        out[body_at:body_at] = [f'import type {{ {", ".join(core)} }} from "@core/types";', ""]
    return "\n".join(out)


def extras() -> dict[str, str]:
    """Each extra's api-types.ts (plugins/<id>/web/api-types.ts), from its extra_<id>/schemas.py."""
    import importlib
    root = os.path.join(os.path.dirname(APP), "plugins")
    out = {}
    for xid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if os.path.exists(os.path.join(root, xid, f"extra_{xid}", "schemas.py")):
            sys.path.insert(0, os.path.join(root, xid))
            mod = importlib.import_module(f"extra_{xid}.schemas")
            out[os.path.join(root, xid, "web", "api-types.ts")] = render(mod, f"plugins/{xid}/extra_{xid}/schemas.py")
    return out


if __name__ == "__main__":
    files = {OUT: render(), **extras()}
    for path, text in files.items():
        with open(path, "w") as f:
            f.write(text)
        print(f"wrote {os.path.relpath(path)}")
