"""Which engine is closer to the exact answer? Both round vectors to 8 bits; TRAVO_LM_EXACT=1 does not."""
import json, os, subprocess, sys, urllib.request
from pathlib import Path
B, G, U = str(Path.home() / ".local/share/travo/bin/travo-lm"), sys.argv[1], sys.argv[2]
def mine(p, **env):
    out = subprocess.run([B, G, "scores", p], capture_output=True, env=os.environ | env).stdout.decode(errors="replace")
    return {int(x.split("\t")[0]): float(x.split("\t")[1]) for x in out.splitlines() if x.split("\t")[0].isdigit()}
def theirs(p):
    r = json.load(urllib.request.urlopen(urllib.request.Request(U + "/completion", json.dumps({"prompt": p, "n_predict": 2, "temperature": 0, "n_probs": 10, "cache_prompt": False}).encode(), {"content-type": "application/json"})))
    return {t["id"]: t["logprob"] for t in r["completion_probabilities"][0]["top_logprobs"]}
sums = {"travo-lm": [], "llama.cpp": []}
for p in ["The capital of France is", "def fibonacci(n):\n", "Water boils at", "In 1969, humans first", "The opposite of hot is", "The three primary colours are", "Once upon a time", "To be, or not to be,"]:
    exact, a, b = mine(p, TRAVO_LM_EXACT="1"), mine(p), theirs(p)
    shared = exact.keys() & a.keys() & b.keys()
    top = max(shared, key=exact.get)
    for name, got in (("travo-lm", a), ("llama.cpp", b)):
        sums[name] += [abs((got[t] - got[top]) - (exact[t] - exact[top])) for t in shared if t != top]
for name, d in sums.items():
    print(f"{name}: average distance from the exact score {sum(d) / len(d):.3f}, largest {max(d):.3f} ({len(d)} scores)")
