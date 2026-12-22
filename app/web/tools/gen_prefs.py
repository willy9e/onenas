"""Write app/web/src/prefs-types.ts from the server's list of interface options (app/onenas/prefs.py).

tests/test_prefs.py fails when the file is out of date: run
    python app/web/tools/gen_prefs.py
from the repo root and commit the result.
"""
import json
import os
import sys

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # app/
OUT = os.path.join(APP, "web", "src", "prefs-types.ts")


def render() -> str:
    sys.path.insert(0, APP)
    from onenas import prefs
    lines = ["// Made by web/tools/gen_prefs.py from app/onenas/prefs.py. Don't edit by hand.", "", "export interface PrefValues {"]
    for key, (kind, _, d) in prefs.SPEC.items():
        ts = {"bool": "boolean", "int": "number", "str": "string", "list": "string[]", "dictstr": "Record<string, string>",
              "dictint": "Record<string, number>"}.get(kind) or " | ".join(json.dumps(x) for x in d)
        lines.append(f"  {json.dumps(key)}: {ts};")
    lines += ["}", "", "export type PrefKey = keyof PrefValues;", "",
              "export const PREF_DEFAULTS: PrefValues = " + json.dumps(prefs.defaults(), indent=2) + ";", "",
              "/** The limits of each number option [lowest, highest] */",
              "export const PREF_RANGES: Partial<Record<PrefKey, [number, number]>> = " +
              json.dumps({k: list(d) for k, (kind, _, d) in prefs.SPEC.items() if kind == "int"}) + ";", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    with open(OUT, "w") as f:
        f.write(render())
    print("wrote src/prefs-types.ts")
