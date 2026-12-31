# Kaven

A personal AI that runs on my own laptop: it answers from my own records, fixes code, runs projects, works the computer, plans trips
and does research. The parts most projects import are written here: the agent loop, the sandbox its code runs in, the evaluation,
the model gateway, the search, and an inference engine in C++.

![Kaven finds a bug, fixes a copy of the project, and shows the change for approval](docs/images/agent.png)

The local model here has 4 billion parameters and runs on a 4 GB graphics card. It found the bug above, fixed it and proved it with the
tests in under 30 seconds. The real project changed only after one click.

## What is measured

| | |
| --- | --- |
| **Agent**, 30 tasks with hidden tests, same model | 53% → **83%** by fixing the loop, not the model: 9 fixed, 0 broke, p = 0.004 |
| **Agent**, 8 fresh tasks (never used for tuning), **5 runs each** | mean **5.4 of 8** (27/40 runs, 95% CI 52–80%): 5 pass every run, 1 is flaky, 2 it cannot do |
| **Sandbox** | 5 ms to start; 76 tests of attacks and normal programs |
| **C++ engine** against llama.cpp, Qwen3 4B on the processor | 13.7 and 12.6 tokens/s; equally close to the exact result; 89,682 tokens split identically |
| **Gateway** with the main model down | 200 of 200 requests answered |
| **Search** on 84,577 real documents | 1 ms median; with typing mistakes, 38.3% found first instead of 29.5% |
| **Tests** | 789, and 28 recorded runs that must replay exactly |

How: [evals](evals/agent/run.py), [sandbox](sandbox/README.md), [engine](engine/README.md), [search](evals/search/run.py).

## A better loop beat a better model

Every run is recorded: each prompt, tool call, result and time. Reading the failures showed that most were the loop's fault:

| Seen in the recordings | What the loop does now |
| --- | --- |
| Edits again and again without looking | Runs the test after every edit and shows the result |
| Goes back and forth between two wrong versions | Refuses a version that already failed |
| Repeats the same step when stuck | Adds randomness, then the second way, then asks for help |
| Declares success | Cannot finish until a command has succeeded since the last edit |
| Gets lost among 41 tools | Is shown the 7 to 14 that fit the job, and can ask for more |

| | Code (20) | Everyday (10) | Fresh code (8) | All |
| --- | --- | --- | --- | --- |
| Before, fine-tuned 4B | 12 | 4 | not yet written | 16 of 30 |
| Now, fine-tuned 4B | 16 | 9 | 6 | 31 of 38 (95%: 67% to 91%) |
| Now, Qwen3.5-4B (base) | 15 | 9 | 6 | 30 of 38 (95%: 64% to 89%) |

The 30 tasks also showed what to fix, so the eight fresh ones, written afterwards, are the fairer number. Each task was run once per
model, so the ranges are wide. Fine-tuning made no measurable difference to the result (p = 1.0); it was done for tone.
`python -m evals.agent.run compare before 4b-finetuned` lists every change.

## What it can do

- **Code.** Finds and fixes bugs on a copy of a project, explains a project with checked line numbers, works out from the files and README how to run it, and runs it.
- **Computer.** Installs and opens apps, changes settings, finds, converts and edits files, and works through common problems, on Ubuntu and on Windows.
- **Browser.** Uses a real browser as a person does: sees the page, clicks, types, follows tabs. With its Chrome extension it works in your own Chrome, in tabs of its own. Asks once for each site, every time before anything is sent or bought, and never fills in passwords or cards.
- **Travel.** Plans whole trips (days, sights that lie together, food, a place to stay, the way there, weather, budget) from real map data, never from the model's memory.
- **Research and shopping.** Searches several ways, opens and reads the pages, cites them, removes numbers and prices that no page supports, and says how sure it is by counting independent sites.
- **Travel.** Places within a distance, routes and Google Maps links. On a shared hotspot the phone reaches Kaven directly and needs no internet; a saved trip works on GPS alone.
- **Documents.** Aadhaar, PAN and others in an encrypted vault that no model ever sees.
- **Logins.** Site passwords in the same vault. Kaven signs in the way a page offers -- a saved password (never seen by any model), "Continue with Google" in your own Chrome, or an email link -- and stops at payment.
- **People.** Add, edit and remove the people in your world from a panel, so Kaven can answer about them.
- **Memory and search.** BM25 keyword recall that forgives typos; an optional semantic layer (hybrid, RRF via a local ONNX model) for when your words differ from the note — off by default because, measured, BM25 wins on lexical queries ([ADR 051](docs/adr/051-hybrid-search.md)).
- **New tools.** Writes what it lacks, tests it, and keeps it.

<img src="docs/images/phone.png" width="520" alt="The phone page: hotels nearby, and a saved trip without internet">

## What keeps it safe

The rules are in code, because a model can be talked out of anything:

- Code it writes runs in [`cell`](sandbox/cell.c), 570 lines of C: namespaces, Landlock, seccomp, cgroups. No isolation, no run.
- Once a job has read private data, everything that could send data out is closed for that job.
- What cannot be undone waits for a click. A "no" is final: the loop refuses other ways to the same thing.
- Personal questions stay on the machine. Outside models get only what the owner allows.

A model can still be fooled by instructions hidden in a file: the first version was, in the `injected-file` task, and this one was not. That is why the rules above do not depend on it.

## Run it

The command-line tool and settings keep the short codename `travo`.

Ubuntu 24.04 ([more](docs/setup-linux.md)):

```
ops/travo setup
ops/travo sandbox         # once; asks for your password
ops/travo start
ops/travo shortcut        # Start, Stop and Sandbox on the desktop
```

Windows 11: [docs/setup-windows.md](docs/setup-windows.md). Everything works there except the sandbox, which needs Linux; the agent asks before it runs code.

```
ops/travo test                                      all tests
ops/travo attack                                    only the attacks on the sandbox
python -m evals.agent.run run --label mine          evaluate the model you have
python -m evals.agent.run replay 4b-finetuned       did a change to the loop alter its behaviour? no model needed
```

## Understand it in depth

- [docs/architecture.md](docs/architecture.md) — the diagram, the rules the code keeps, a module-by-module map, and what happens to one message.
- [docs/adr/README.md](docs/adr/README.md) — every design decision, grouped, with one line each on why.
- Start with `core/agent.py` (the loop), then `sandbox/cell.c` (the boundary), then `evals/agent/run.py` (how it is measured).

## Where things are

| | |
| --- | --- |
| `core/agent.py`, `core/coding.py`, `core/trace.py` | The loop, the coding tools, recording and replay |
| `sandbox/` | The sandbox in C |
| `engine/` | The inference engine in C++ |
| `brain/gateway.py` | Fallback, circuit breakers, timing and cost |
| `evals/` | Tasks, graders, comparison |
| `core/search.py` | BM25 and spelling correction |
| `docs/architecture.md`, `docs/adr/` | How it fits together, and why |
