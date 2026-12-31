# ADR 011: Owner profile in context and memory, not in weights

Status: accepted, 2026-12-21. Applies ADR 005 (facts in memory, behaviour in weights).

## Decision

- TRAVO's operating rules (`brain/prompts/system.md`) make one person its owner: it does what he asks without asking
  for confirmation, stays loyal to his long-term interests, says so in a sentence when a plan works against his
  goals, and stops only for a missing credential, spending money, messages to other people, deleting important data
  or a public deployment.
- His profile lives outside the repo in `TRAVO_DATA_DIR/profile/`: `core.md` (short summary, added to every chat and
  Ask prompt) and `facts.json` (detailed facts, loaded into the database as people, projects and memories by
  `ops/scripts/load_profile.py`, every write audit-logged with actor `owner`).
- Chat also gets the stored records relevant to his latest message. Ask may answer a question about him from the
  profile when no record matches.

## Why not fine-tune now

- Facts in weights cannot be inspected, corrected or deleted, which his own rules require; memory can.
- A 4B model cannot be fine-tuned on a 4 GB GPU. Fine-tuning is Phase 4 (rented GPU, reviewed data) and is for
  behaviour and style, not facts.

## Revisit when

Phase 4: train on reviewed conversations for tone and working style; facts stay in memory.
