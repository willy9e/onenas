"""The web code's list of settings must match the server's."""
import os
import runpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_settings_types_up_to_date():
    gen = runpy.run_path(os.path.join(ROOT, "app", "web", "tools", "gen_settings.py"))
    with open(gen["OUT"]) as f:
        have = f.read()
    assert have == gen["render"](), "app/web/src/settings-types.ts is out of date: run python app/web/tools/gen_settings.py"
