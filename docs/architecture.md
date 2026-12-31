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
