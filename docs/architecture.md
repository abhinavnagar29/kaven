# Architecture

```mermaid
flowchart TB
  phone[Phone page] --> api
  page[Control Centre] --> api[FastAPI: api/main.py]
  api --> vault[(Vault, encrypted)]
  api --> agent[Agent loop: core/agent.py]
  api --> gateway[Gateway: brain/gateway.py]
  agent --> everyday[Everyday tools]
  agent --> coding[Coding tools on a copy]
  everyday --> cell
  coding --> cell[[cell: sandbox in C]]
  agent --> trace[(Run records)]
  trace --> evals[Evals and replay]
  gateway --> local[Local model: llama.cpp, Ollama or travo-lm]
  gateway -. only non-personal questions .-> outside[Outside models]
  api --> pg[(PostgreSQL: tasks, people, projects, memories)]
```

## Rules the code keeps

1. **The model proposes, code writes.** Changes to stored facts go through validated functions with an audit log (ADR 006).
2. **What cannot be undone waits for a click**, and a refusal is final (ADR 035, 036).
3. **Private data closes the way out.** Once a job has read his files or records, searching, browsing and online tools are off for that job. A trick in a web page can then ask for his data, but has nowhere to send it (ADR 015).
4. **Untrusted code runs in the sandbox or not at all** (ADR 029).
5. **Identity numbers never enter a prompt** (ADR 039).
6. **Text from outside is fenced off** and followed by a reminder of the real job.

Rules 1 to 5 do not depend on the model behaving well. Rule 6 does, so it is only a second line of defence.

The decisions behind each part are in `docs/adr/`.

## The code, module by module

| Area | Files | What it does |
| --- | --- | --- |
| **HTTP + UI** | `api/main.py`, `ui/index.html`, `ui/phone.html` | FastAPI app; the control centre and the phone PWA (offline maps, trips). |
| **Routing** | `brain/router.py`, `core/intent.py` | Mends typos, then decides: local answer, web research, an agent job, or escalate — personal questions never leave the machine. |
| **Model serving** | `brain/gateway.py`, `brain/providers/*` | One gateway with fallback, circuit breakers, timing and cost, over llama.cpp / Ollama / the C++ engine / Groq. |
| **The agent** | `core/agent.py`, `core/coding.py`, `core/playbooks.py`, `core/trace.py` | The loop, the two tool sets (everyday / coding), the playbooks + failure ladder, and run recording/replay. |
| **Sandbox** | `sandbox/cell.c`, `core/sandbox.py` | Runs model-written code isolated (namespaces, Landlock, seccomp, cgroups), or refuses. |
| **Memory** | `memory/`, `core/recall.py`, `core/search.py`, `core/capture.py` | Postgres records; capture files notes; recall retrieves with BM25 + spelling correction (lexical only — see ADR 034). |
| **Private data** | `core/vault.py` | Documents and logins, AES-256-GCM, never shown to a model. |
| **The world** | `core/travel.py`, `core/trip.py`, `core/weather.py`, `core/browser.py`, `core/chrome.py`, `brain/research.py` | Places/routes/trips, weather, a real browser, and research that reads pages and counts its sources. |
| **The computer** | `core/computer.py`, `core/files.py`, `core/project.py`, `core/explain.py`, `core/terminal.py`, `core/device.py` | Install/settings, files, running projects, explaining code, the terminal, read-only health checks. |
| **Evaluation** | `evals/agent/*`, `evals/search/*` | Hidden-test tasks, graders, before/after comparison, and exact replay of recorded runs. |
| **The engine** | `engine/` | A Qwen3 inference engine in C++ (GGUF, BPE, KV cache, AVX2 4-bit kernels). |

## What happens to one message

**A chat message** (`POST /chat`): typos mended → is it about his documents? answer from the vault, apart from the chat → is it a trip, weather, or a place? the travel/weather tools → is it a real-world fact (a product, a price, "is X open")? the browser-research path → is it a multi-step job? start an agent → otherwise the local model answers, through the gateway, which can escalate only non-personal questions.

**An agent job** (`POST /agent`): the loop picks the 7–14 tools that fit the goal, then each turn the model returns one JSON step; code runs it (a sandboxed command, a browser action with approval, a file change behind one click); a playbook guides the job and the failure ladder decides what happens after an error; every step is recorded so the run can be replayed later with no model.

## Reading order for a newcomer

1. This file, then [`docs/adr/README.md`](adr/README.md) for *why*.
2. `core/agent.py` — the loop is the heart of the project.
3. `sandbox/cell.c` with [`sandbox/README.md`](../sandbox/README.md) — the security boundary.
4. `evals/agent/run.py` — how the agent is measured and replayed.
