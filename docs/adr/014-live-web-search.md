# ADR 014: Live web search through a dedicated search API, answered by the local model

Status: accepted, 2026-12-24. Not yet run against the real Tavily API (no key configured yet).

## Context

The owner wants TRAVO to research and search the web. A plain chat-completion call to DeepSeek or Anthropic, as made
by `brain/providers/external.py`, has no internet access, so asking one for current facts invites invented answers.

## Decision

- `brain/providers/search.py` calls Tavily's search API. `brain/research.py` gives the results to the local model,
  which must answer only from them and cite each claim as `[W1]`, `[W2]`; the cited URLs are appended to the reply.
- `/chat` searches when `brain/router.py` classifies the message as `current_info` (which now includes "search for",
  "google", "look up", "research this") and `TRAVO_TAVILY_API_KEY` is set. The key alone enables search;
  `TRAVO_ALLOW_ESCALATION` does not gate it.
- Without a Tavily key, `current_info` questions go to an external model if escalation is on. That model cannot
  browse, so such answers may be out of date.
- What leaves the machine: the text of the message, sent to Tavily. Profile, records and chat history are not sent.
- Messages that `router.is_personal()` matches are never searched. It is a word check (I, me, my, mine, myself,
  the owner; request idioms like "for me" are ignored). It cannot recognise personal content without those words, such
  as a question naming a friend.
- Each search is logged in `TRAVO_DATA_DIR/logs/escalations.jsonl` with `"kind": "search"`.

## Risks

- Web pages are untrusted text placed in the prompt. A page could try to instruct the model. The chat path has no
  tools and writes no memory, so the damage is limited to a wrong answer; revisit before giving chat any tools.
- One search per message, no follow-up queries: this is lookup, not multi-step research.
