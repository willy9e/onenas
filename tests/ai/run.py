"""How well a model reads household papers: the first 14 of docs.py, with OneNAS's own questions. Needs Ollama
with the model on it, and OneNAS's packages. From the repository:

    MODEL=gemma4:e2b OLLAMA_URL=http://localhost:11434 DATABASE_URL=postgresql://x python tests/ai/run.py
"""
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "addons", "ai"), os.path.dirname(os.path.abspath(__file__))]
import docs  # noqa: E402
from onenas import config  # noqa: E402

from addon_ai import ollama  # noqa: E402

config.OLLAMA_MODEL = os.environ["MODEL"]
right = asked = 0
took = []
for d in docs.D[:docs.FIRST]:
    t = time.time()
    a, n, bad = docs.score(d, ollama.classify(d, docs.FOLDERS))
    took.append(time.time() - t)
    right, asked = right + a, asked + n
    print(f"{d['name']:28} {took[-1]:4.0f} s  {a}/{n}", bad, flush=True)
print(f"{config.OLLAMA_MODEL}: {right} of {asked} right, {sum(took[1:]) / len(took[1:]):.0f} s a file")
