import os, resource, sys, time
sys.path[:0] = ["/app", os.path.dirname(__file__)]
import docs, numpy as np, requests
from onenas import meaning
meaning.download(); assert meaning.ready()
own = lambda x, k="document": np.array(meaning.vector(x, k))
def oll(x, k="document"):
    v = np.array(requests.post("http://localhost:11434/api/embed", json={"model": "nomic-embed-text", "input": ("search_query: " if k == "query" else "search_document: ") + x}).json()["embeddings"][0]); return v / np.linalg.norm(v)
T = [d["name"] + " " + d["text_content"] for d in docs.D]; own("warm up")
t = time.time(); A = np.array([own(x) for x in T]); print("OWN", round((time.time() - t) / len(T) * 1000), "ms each", "peak MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
O = np.array([oll(x) for x in T]); print("SAME as Ollama's:", np.round((A * O).sum(1), 3).tolist())
Q = [("electricity bill", 0), ("what did I buy at the hardware store", 1), ("rental contract for the tenant", 2), ("car insurance", 4), ("wages and tax form from my job", 5), ("dentist visit", 6), ("roof repair cost", 7),
     ("salary slip", 8), ("flight to portugal", 9), ("how to bake bread in a skillet", 10), ("plates renewal", 11), ("teacher meeting", 13), ("humidity machine instructions", 12), ("savings account", 3)]
for n, X, q in (("own docs, own words", A, own), ("Ollama docs, own words", O, own), ("all Ollama", O, oll)):
    r = [int(np.argmax(X @ q(w, "query"))) == i for w, i in Q]; print("FOUND", n, sum(r), "/", len(r), [Q[k][0] for k, y in enumerate(r) if not y])
