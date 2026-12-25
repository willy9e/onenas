"""Which document types a model mixes up: papers.py's made-up papers, asked OneNAS's own question. From the repository:

    MODEL=gemma4:e2b OLLAMA_URL=http://localhost:11434 DATABASE_URL=postgresql://x python tests/ai/run_types.py

AT_ONCE=4 asks about four at a time (Ollama has to be started with OLLAMA_NUM_PARALLEL=4).
"""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "addons", "ai"), os.path.dirname(os.path.abspath(__file__))]
import papers  # noqa: E402
from onenas import config, facts, reading  # noqa: E402

from addon_ai import ollama  # noqa: E402

config.OLLAMA_MODEL = os.environ["MODEL"]
FOLDERS = ["Documents", "Documents/Taxes", "Documents/School", "Documents/Business", "Photos", "Work"]


def ask(d):
    t = time.time()
    try:
        r = ollama.classify(d, FOLDERS)
        said = r["doc_type"]
        return d, said, reading._filled(r, facts.read(d))["doc_type"], time.time() - t
    except Exception as e:
        return d, f"failed: {e}", None, time.time() - t


start, right = time.time(), 0
with ThreadPoolExecutor(int(os.environ.get("AT_ONCE", "1"))) as pool:
    for d, said, got, took in pool.map(ask, papers.D):
        ok = got in d["want"]
        right += ok
        print(f"{'ok ' if ok else 'NO '} {d['name']:36} {took:4.0f} s  wanted {' or '.join(d['want'])}, got {got}" + (f" (the model said {said})" if said != got else ""), flush=True)
print(f"{config.OLLAMA_MODEL}: {right} of {len(papers.D)} right in {time.time() - start:.0f} s")
