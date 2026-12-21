"""schemas.ROUTES names real routes, and app/web/src/api-types.ts is made from schemas.py."""
import os
import runpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_routes_exist():
    from onenas import api, responses
    assert responses.ON, "conftest sets ONENAS_CHECK_RESPONSES=1"
    assert responses.routes_missing(api.app) == []


def test_api_types_up_to_date():
    gen = runpy.run_path(os.path.join(ROOT, "app", "web", "tools", "gen_api_types.py"))
    with open(gen["OUT"]) as f:
        have = f.read()
    assert have == gen["render"](), "app/web/src/api-types.ts is out of date: run python app/web/tools/gen_api_types.py"
    for path, text in gen["extras"]().items():
        with open(path) as f:
            assert f.read() == text, f"{os.path.relpath(path, ROOT)} is out of date: run python app/web/tools/gen_api_types.py"


def test_extras_lists_up_to_date():
    """plugins/*/extra.json and plugins/index.json match the extras' files (what a NAS checks)."""
    b = runpy.run_path(os.path.join(ROOT, "scripts", "build_extras.py"))
    for path, text in b["render"]().items():
        with open(path) as f:
            assert f.read() == text, f"{os.path.relpath(path, ROOT)} is out of date: run python3 scripts/build_extras.py"
