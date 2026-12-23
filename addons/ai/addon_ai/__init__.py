"""AI: summaries, details and folders for files in the AI's own words, hard scans read, and Ask. It runs in
a container on this NAS (local.py) or in Ollama on another computer. Without it, OneNAS reads files by
rules (facts.py in the core)."""
from onenas import config
from onenas.addons import Addon

from . import ask, check, local, models, ollama

ADDON = Addon(
    id="ai",
    routers=[ask.router, models.router],
    limited=[r"/api/ask$"],
    hooks={"ai": lambda: ollama if config.OLLAMA_URL else None, "removed": local.turn_off},
    checks={"ai": ("AI", "ask", check.check)},
    activity=[("POST", r"/api/ai/local$", "settings", "Turned the AI on this NAS on or off"), ("PUT", r"/api/ai$", "settings", "Changed the AI's address or models")],
    services=local.services,
)
