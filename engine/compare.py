"""Check travo-lm against llama.cpp on the same model file: token splitting, next-token scores, whole answers, speed.

    python3 compare.py MODEL.gguf http://127.0.0.1:8082      (a llama-server running that file on the processor)
"""
import json
import random
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

MODEL, URL = sys.argv[1], sys.argv[2]
BIN = str(Path.home() / ".local/share/travo/bin/travo-lm")
PROMPTS = ["The capital of France is", "def fibonacci(n):\n", "Water boils at", "भारत की राजधानी", "In 1969, humans first", "SELECT name FROM users WHERE",
           "The opposite of hot is", "To be, or not to be,", "E = mc^2 means", "The three primary colours are", "import numpy as np\n", "Once upon a time"]


def ask(path, body):
    request = urllib.request.Request(URL + path, json.dumps(body).encode(), {"content-type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=300))


def mine(*args, text=None):
    done = subprocess.run([BIN, MODEL, *args], input=text, capture_output=True)
    if done.returncode:
        raise SystemExit(done.stderr.decode())
    return done.stdout.decode(errors="replace"), done.stderr.decode()


rng = random.Random(3)
root = Path(__file__).resolve().parent.parent
texts = [p.read_text(encoding="utf-8", errors="replace") for p in [*root.glob("core/*.py"), *root.glob("engine/*.cpp"), *root.glob("docs/adr/*.md")][:60]]
alphabet = ["a", "Z", "é", "न", "म", "中", "文", "😀", "1", "٣", "½", " ", "  ", "\n", "\r\n", "\t", "'s", "'LL", "'", ".", "!!", "-", "_", "\u00a0", "\u3000", "ß", "ǅ", "ñ", "<|im_start|>", "\u200b", "e\u0301"]
texts += ["".join(rng.choices(alphabet, k=60)) for _ in range(60)]
if "--quick" in sys.argv:
    texts = texts[-12:]
same = total = 0
for text in texts:
    want, got = ask("/tokenize", {"content": text, "parse_special": True})["tokens"], [int(t) for t in mine("tokens", text=text.encode())[0].split()]
    total += len(want)
    same += want == got
    if want != got:
        at = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), min(len(want), len(got)))
        print("tokens differ:", repr(ask("/detokenize", {"tokens": want[max(0, at - 2):at + 3]})["content"]), want[at:at + 3], got[at:at + 3])
print(f"tokens: {same} of {len(texts)} texts split identically ({total:,} tokens)")

worst = top = compared = 0
for p in PROMPTS:
    out = [line.split("\t")[:2] for line in mine("scores", p)[0].splitlines() if re.match(r"\d+\t", line)]
    reply = ask("/completion", {"prompt": p, "n_predict": 4, "temperature": 0, "n_probs": 10, "cache_prompt": False, "return_tokens": True})
    if reply.get("completion_probabilities", [{"id": -1}])[0]["id"] != reply["tokens"][0]:
        continue  # it reports no scores for a token that is only half a character
    theirs = reply["completion_probabilities"][0]["top_logprobs"]
    compared += 1
    theirs, ours = {t["id"]: t["logprob"] for t in theirs}, {int(i): float(s) for i, s in out}
    shared = theirs.keys() & ours.keys()
    base = max(shared, key=ours.get)
    worst = max([worst, *(abs((ours[t] - ours[base]) - (theirs[t] - theirs[base])) for t in shared)])
    top += max(ours, key=ours.get) == max(theirs, key=theirs.get)
print(f"scores: the likeliest token agrees for {top} of {compared} prompts; scores differ by at most {worst:.3f}")

exact = 0
for p in PROMPTS:
    a = mine("generate", p, "-n", "40")[0].rstrip("\n")
    b = ask("/completion", {"prompt": p, "n_predict": 40, "temperature": 0, "cache_prompt": False})["content"].rstrip("\n")
    exact += a == b
    if a != b:
        n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        print(f"  {p!r} differs after {n} characters: {a[n - 15:n + 15]!r} / {b[n - 15:n + 15]!r}")
print(f"answers: {exact} of {len(PROMPTS)} identical for 40 tokens")
print(mine("bench")[1].strip())
prompt = "The history of computing is the history of people finding better ways to give work to machines. " * 16
t = ask("/completion", {"prompt": prompt, "n_predict": 64, "temperature": 0, "cache_prompt": False, "ignore_eos": True})["timings"]
print(f"llama.cpp: read {t['prompt_n']} tokens at {t['prompt_per_second']:.1f} a second, wrote {t['predicted_n']} at {t['predicted_per_second']:.1f} a second")
