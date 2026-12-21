"""Write web/src/settings-types.ts from the server's settings table (app/onenas/config.py).

The web code reads settings by name; this keeps the names and value types in step with the server.
tests/test_web_settings_types.py fails when the file is out of date: run
    python web/tools/gen_settings.py
from the repo root and commit the result.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "web", "src", "settings-types.ts")
TS = {str: "string", bool: "boolean", int: "number", float: "number", list: "string[]"}


def render() -> str:
    sys.path.insert(0, os.path.join(ROOT, "app"))
    from onenas import config
    lines = ["// Made by web/tools/gen_settings.py from app/onenas/config.py. Don't edit by hand.",
             "",
             "/** A secret setting: the server only says whether it has been filled in. */",
             "export interface SecretSetting { set: boolean }",
             "",
             "export interface SettingValues {"]
    for key, (attr, _, secret) in config.SETTINGS.items():
        if secret:
            ts = "SecretSetting"
        else:
            v = getattr(config, attr)
            ts = TS.get(type(v))
            if ts is None:
                raise SystemExit(f"{key}: no TypeScript type for {type(v).__name__}")
        lines.append(f"  {key}: {ts};")
    lines += ["}", "", "export type SettingKey = keyof SettingValues;", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    with open(OUT, "w") as f:
        f.write(render())
    print(f"wrote {os.path.relpath(OUT, ROOT)}")
