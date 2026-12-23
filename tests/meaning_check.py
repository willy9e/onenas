"""Search by meaning with its real model, in CI (inside the built image): downloads it, which checks its
checksum, then looks for the sample papers (tests/ai/docs.py) in words that aren't on them."""
import os
import sys
import time

sys.path[:0] = ["/app", os.environ.get("DOCS", "/ai")]
import docs  # noqa: E402
from onenas import meaning  # noqa: E402

ASK = {"what I owe for electricity": "scan0012.pdf", "apartment rental contract": "Lease_signed.pdf", "how much did I make last year": "W2_2025.pdf", "fixing the roof": "Invoice 1187.pdf",
       "plane tickets": "confirm.pdf", "bread recipe": "notes-cornbread.txt", "renew my car tags": "DMV.pdf", "home insurance coverage": ("document(3).pdf", "HO3.pdf"), "pet doctor": "vet.pdf",
       "water company": "water_nov.pdf", "furnace and air conditioning replacement quote": "Whitfield estimate.pdf", "college payment": "tuition.pdf"}
meaning.download()
assert meaning.ready()
t = time.time()
have = [(d["name"], meaning.vector(d["name"] + " " + d["text_content"][:2000])) for d in docs.D]
print(f"{(time.time() - t) / len(have) * 1000:.0f} ms a file")
bad = 0
for q, want in ASK.items():
    v = meaning.vector(q, "query")
    top = sorted(have, key=lambda h: -sum(a * b for a, b in zip(v, h[1])))[:3]
    ok = any(n in (want if isinstance(want, tuple) else (want,)) for n, _ in top[:2])
    bad += not ok
    print("ok " if ok else "BAD", f"{q:50}", [n for n, _ in top])
sys.exit(f"{bad} searches went wrong" if bad else 0)
