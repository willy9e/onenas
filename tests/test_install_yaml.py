"""The YAML in the README is the one in onenas-install.yml, which CI tries with real Docker."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_readme_shows_the_same_yaml():
    readme = (ROOT / "README.md").read_text()
    shown = readme.split("```yaml\n# Installs OneNAS", 1)[1].split("```", 1)[0]
    assert "# Installs OneNAS" + shown == (ROOT / "onenas-install.yml").read_text()
