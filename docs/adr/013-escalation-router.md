# ADR 013: Escalate to an external model for a narrow set of categories, never for personal facts

Status: accepted, 2026-12-24.

## Context

The owner wants TRAVO to feel more capable at coding, security/network/hardware reasoning, and to stop guessing
when it is out of its depth. The 4B (and any realistically self-hostable) local model cannot be fine-tuned into
being a strong coder or security reasoner -- that capability comes from a base model's scale and pretraining, not
from a few hundred personal examples (ADR 011 already established this for facts; the same holds for skill).
The actual lever for better reasoning is *which model answers*, not more training data.

## Decision

- `brain/router.py` classifies every chat question into a category (`classify()`, regex-based, no model call) and
  decides (`decide()`) whether to escalate to an external frontier API instead of answering locally.
- Three categories are routed away from the local model whenever escalation is available: `coding_hard`,
  `current_info` (anything needing live/current data), `security_deep`. Everything else stays local.
- **Questions recognised as personal never escalate.** `/chat` checks `router.is_personal()` first, before the
  category. It is a word check (I, me, my, mine, myself, owner), so it can miss personal content worded without
  those words, such as a question naming a friend. Pasted code or logs are sent as typed.
- Escalation is off by default: it needs both `TRAVO_ALLOW_ESCALATION=true` in `.env` and a configured key for a
  provider that handles that category (`brain/providers/external.py`: Anthropic, DeepSeek). No key, no call.
- By default only the bare question is sent externally, never the owner's profile or stored records
  (`TRAVO_ESCALATE_WITH_CONTEXT` must be explicitly set to include them).
- Every escalation attempt -- successful or failed -- is appended to `TRAVO_DATA_DIR/logs/escalations.jsonl`
  (`log_escalation()`): when, the question, category, provider, and whether it answered. Nothing that leaves the
  machine is silent.
- The Control Centre shows which answers were escalated: the reply is prefixed `[answered via <provider>]`.
  Local answers carry no tag, so ordinary chat stays unchanged.

## Fine-tuning's role here

Fine-tuning still has a legitimate, narrow job in this picture: teaching the *judgment* of saying "I'm not
confident, let me check" instead of bluffing, and the owner's voice/pushback style. It does not teach coding skill,
security knowledge, or anything that should instead come from routing to a stronger model. Keep training data
scoped to behavior and judgment, not facts or capability (ADR 011) -- this ADR extends that same line to "skill,"
not just "facts."

## Why this shape

- Category-first, not confidence-score-first: scoring the local model's own confidence would need a structured
  JSON response, which conflicts with `/chat` being a plain streamed reply. Deterministic keyword categories cost
  nothing to run on every message and need no model round-trip. Revisit if `/chat` moves to structured output.
- The privacy gate is checked first, so changes to the category keyword lists cannot override it. It is only as good
  as its own word list (see above).
- Keys live only in `.env`, never in a prompt, never in training data: the same discipline as ADR 012, for the
  same reason -- fine-tuned GGUFs in this project get uploaded to public Colab/Kaggle environments and shared via
  Drive links, so a secret baked into weights would be one shared link away from exposed.

## Revisit when

- `/chat` gains structured output, making a real per-answer confidence score possible (would replace or
  supplement category-based escalation).
- A category's keyword list proves too broad or narrow in practice -- edit `brain/router.py`'s regexes directly;
  they are the whole mechanism, no training involved.
- A third escalation provider is wanted: add it to `brain/providers/external.py`'s `ASK_FN` map and
  `core.config.Settings`.
