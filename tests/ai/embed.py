import hashlib, json, os, sys, time, resource
sys.path[:0] = ["/app", os.path.dirname(__file__)]
import docs, numpy as np, onnxruntime as ort, requests
from tokenizers import Tokenizer
B = "https://huggingface.co/nomic-ai/nomic-embed-text-v1.5/resolve/main/"
for f in ("onnx/model_quantized.onnx", "tokenizer.json", "vocab.txt"):
    b = requests.get(B + f, timeout=300).content; open("/tmp/" + os.path.basename(f), "wb").write(b); print("FILE", f, len(b), hashlib.sha256(b).hexdigest())
print("REV", requests.get("https://huggingface.co/api/models/nomic-ai/nomic-embed-text-v1.5").json()["sha"])
o = ort.SessionOptions(); o.intra_op_num_threads = 2
t = time.time(); s = ort.InferenceSession("/tmp/model_quantized.onnx", o); print("LOAD", round(time.time() - t, 1), "s", [i.name for i in s.get_inputs()], [x.name for x in s.get_outputs()], s.get_outputs()[0].shape)
tk = Tokenizer.from_file("/tmp/tokenizer.json"); tk.enable_truncation(512)
def own(x):
    e = tk.encode(x); i = np.array([e.ids]); m = np.array([e.attention_mask]); feed = {"input_ids": i, "attention_mask": m, "token_type_ids": np.zeros_like(i)}
    h = s.run(None, {k.name: feed[k.name] for k in s.get_inputs()})[0]; v = (h * m[..., None]).sum(1) / m.sum(); return v[0] / np.linalg.norm(v)
def oll(x): v = np.array(requests.post("http://localhost:11434/api/embed", json={"model": "nomic-embed-text", "input": x}).json()["embeddings"][0]); return v / np.linalg.norm(v)
T = ["search_document: " + d["name"] + " " + d["text_content"] for d in docs.D]
t = time.time(); A = np.array([own(x) for x in T]); print("OWN", round((time.time() - t) / len(T) * 1000), "ms each", "peak MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
O = np.array([oll(x) for x in T]); print("SAME as Ollama's:", np.round((A * O).sum(1), 3))
Q = [("electricity bill", 0), ("what did I buy at the hardware store", 1), ("rental contract for the tenant", 2), ("car insurance", 4), ("wages and tax form from my job", 5), ("dentist visit", 6), ("roof repair cost", 7),
     ("salary slip", 8), ("flight to portugal", 9), ("how to bake bread in a skillet", 10), ("plates renewal", 11), ("teacher meeting", 13), ("humidity machine instructions", 12), ("savings account", 3)]
for n, X, q in (("own docs, own words", A, own), ("Ollama docs, own words", O, own), ("all Ollama", O, oll)):
    r = [int(np.argmax(X @ q("search_query: " + w))) == i for w, i in Q]; print("FOUND", n, sum(r), "/", len(r), [Q[k][0] for k, y in enumerate(r) if not y])
