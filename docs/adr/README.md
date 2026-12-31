# Architecture decisions (ADRs)

Each file records one decision: the context, what was chosen, and why. They are the best way to understand *why* the
code is shaped the way it is. Read them in any order; this index groups them by theme.

## Foundations

- [ADR 001](001-local-only-runtime-no-proprietary-ai-api.md) — Everything runs on the laptop; no proprietary model API is ever a runtime dependency.
- [ADR 004](004-postgresql-as-the-only-datastore.md) — PostgreSQL is the single datastore for tasks, people, projects and memories.
- [ADR 005](005-facts-in-memory-behaviour-in-weights.md) — Facts are stored as records and retrieved; fine-tuning only changes tone, not knowledge.
- [ADR 006](006-the-llm-proposes-code-writes.md) — The model proposes; validated code makes every write, with an audit log.
- [ADR 007](007-hand-written-state-machines-before-any-agent-framework.md) — Deterministic state machines, written by hand, before reaching for an agent framework.
- [ADR 011](011-owner-profile-in-context-and-memory-not-weights.md) — The owner's profile lives in context and memory, never baked into weights.
- [ADR 033](033-two-systems.md) — One codebase for Ubuntu and Windows, with a terminal on both.
- [ADR 009](009-static-html-control-centre-for-milestone-1.md) — A plain static HTML control centre, no build step.

## Models and serving

- [ADR 002](002-qwen3-5-family-4b-primary-2b-fallback.md) — Qwen3.5 4B is the main model, 2B the fallback.
- [ADR 003](003-llama-cpp-behind-a-modelprovider-interface.md) — Every model sits behind one `ModelProvider` interface, so backends swap freely.
- [ADR 010](010-portable-postgresql-and-vulkan-llama-cpp-on-this-laptop.md) — Portable Postgres and a Vulkan llama.cpp build tuned for a 4 GB GPU.
- [ADR 013](013-escalation-router.md) — A narrow set of question types may escalate to an external model; personal facts never do.
- [ADR 032](032-model-gateway.md) — One gateway in front of every model: fallback, circuit breakers, timing and cost.

## The agent loop

- [ADR 015](015-background-agent.md) — The background agent runs on the local model with a few narrow tools.
- [ADR 024](024-chat-auto-escalates-to-agent.md) — Chat is the default; a multi-step request quietly becomes an agent job.
- [ADR 042](042-playbooks.md) — How to do a job is data (playbooks); what happens after a failure is code (the ladder).
- [ADR 043](043-self-made-tools.md) — When no tool fits, the agent builds one, tests it, and keeps it.
- [ADR 044](044-mending-typing-mistakes.md) — Typing mistakes are mended before deciding what a message is about.

## Running and fixing code safely

- [ADR 023](023-code-sandbox.md) — Code first ran in a throwaway folder (superseded by the sandbox, ADR 029).
- [ADR 029](029-isolated-code-runner.md) — Code the agent writes runs inside the `cell` sandbox, or not at all.
- [ADR 030](030-coding-on-a-copy.md) — The coding agent edits a copy; the real project changes only after one approved diff.
- [ADR 037](037-running-projects.md) — Running any project from its own files and README.
- [ADR 038](038-explaining-code.md) — Explaining code with line numbers that are verified to exist.

## Measuring it

- [ADR 031](031-evals-and-replay.md) — The agent is measured on hidden-test tasks, and runs are replayed to catch loop changes.

## Safety and privacy

- [ADR 016](016-read-only-device-checks.md) — The agent may read this PC's network and health, but not change them.
- [ADR 017](017-approved-terminal-commands.md) — Terminal access is one approved command at a time.
- [ADR 019](019-full-desktop-control.md) — Desktop control works by element name, not screen vision, with every click approved.
- [ADR 020](020-single-password-login.md) — A single password, required only once TRAVO is reachable off the laptop.
- [ADR 039](039-document-vault.md) — Identity documents live in an encrypted vault and never reach a model.
- [ADR 041](041-research-that-checks-itself.md) — Confidence is counted from independent sources, not claimed by the model.

## The world: web, files, computer, browser

- [ADR 014](014-live-web-search.md) — Live web search through a search API, with the answer written by the local model.
- [ADR 034](034-own-search.md) — A hand-written BM25 index with spelling correction for recall.
- [ADR 051](051-hybrid-search.md) — Optional semantic layer fused with BM25 (RRF); measured, off by default.
- [ADR 035](035-file-powers.md) — Finding, converting and editing files.
- [ADR 036](036-controlling-the-computer.md) — Installing apps and changing settings from data, not guesses.
- [ADR 045](045-a-browser-like-a-person.md) — The agent uses a real browser the way a person does.
- [ADR 046](046-in-his-own-chrome.md) — The agent can work in the owner's own Chrome, limited to its own tabs.

## Travel and the phone

- [ADR 021](021-phone-access.md) — The phone reaches TRAVO on the shared Wi-Fi or hotspot.
- [ADR 026](026-https-for-phone-access.md) — Self-signed HTTPS for phone/LAN access.
- [ADR 040](040-travel-and-phone.md) — A phone page on a private network, and a trip pack that works with no network.
- [ADR 049](049-offline-maps.md) — The owner's own maps, offline, for saved trips.
- [ADR 022](022-voice.md) — Voice in and out, offline; access is the password, not a voice-print.

## Serving and keeping it alive

- [ADR 025](025-watchdog.md) — A watchdog restarts the model server or API if either dies.
- [ADR 018](018-visible-browser-tab.md) — The browser started as one visible tab with approved clicks (see ADR 045/046).
- [ADR 008](008-develop-on-windows-11-first.md) — Early development targeted Windows first (later unified with Linux).

## Cloud

- [ADR 048](048-cloud-and-groq.md) — An always-online cloud copy that uses Groq as its model.
