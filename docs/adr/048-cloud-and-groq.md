# ADR 048: An always-online cloud copy, with Groq as its model

Status: accepted, 2026-12-31.

## Context

The owner wants the site reachable at all times — his data, trips and research — without the laptop having
to be on, and without paying. The laptop stays the "full power" machine (GPU model, sandbox, computer
control); those cannot run on a small free server.

## Decision

- A separate deployment in `cloud/` (Docker Compose: the API + a pgvector Postgres). It is additive: the
  laptop's offline runtime is unchanged, and uses no key.
- The cloud uses **Groq** (`model_backend=groq`, `brain/providers/llamacpp.GroqModelProvider`) — free, fast,
  OpenAI-compatible — as its main model. The laptop keeps its own local model.
- Cloud-only limits, by design: no `cell` sandbox or C++ engine are built, the terminal and computer/desktop
  control are already laptop-only, and the documents vault is not uploaded.
- Free hosting target: Oracle Cloud Always Free (Ampere ARM VM). Any VPS or even the laptop works the same.
- Later: when the laptop is on, route the model/sandbox to it over Tailscale; Groq is the fallback.

## Why not Streamlit / a free PaaS

Streamlit and free PaaS tiers cannot host a persistent FastAPI backend with Postgres and a model, and sleep
when idle. A tiny always-free VM can, and keeps everything in one place the owner controls.
