# ADR 024: Chat is the default; a multi-step message quietly becomes an agent job

Status: accepted, 2026-12-24.

## Context

The owner asked that TRAVO "start with chat" by default and switch to the agent "on prompt or need of the
work," instead of him picking a mode by hand every time.

## Decision

- The Control Centre now opens in **Chat** mode (was Capture).
- `brain/router.py`'s `needs_agent()` is a deterministic, keyword-based guess (no model call) at whether a
  chat message is really a job needing tools: opening/clicking/browsing, running a command or code, checking
  device state, several steps chained together ("and then", "step by step"). It does not catch everything,
  and sometimes fires on an ordinary sentence that happens to share a word.
- `POST /chat` checks this first. If it fires, `/chat` starts a background agent job (the same mechanism
  `POST /agent` uses, via a shared `_launch_job()`) and replies `202` with `{"agent_job": "<id>"}` (JSON)
  instead of a streamed chat reply. The Control Centre detects the JSON response (by `content-type`) and
  switches that same message into the live agent view (ADR 015's steps, approvals, Stop).
- The **Agent** button is unchanged and still available: a deliberate way to start a job regardless of
  wording, when the guess above would get it wrong.
- Plain "search the web" / "look up" questions are deliberately excluded from `needs_agent()` -- those already
  have a faster, better path (`brain/research.py`, ADR 014) that cites real sources in one step; routing them
  through the full agent loop would be slower for no benefit.

## Limits

- A heuristic, not understanding: it can escalate an ordinary question that happens to contain a trigger word,
  or miss a real multi-step request phrased unusually. The Agent button is the deliberate override either way.
- Only one job runs at a time (ADR 015); a message that auto-escalates while a job is already running gets a
  409, same as pressing the Agent button would.
