# ADR 039: Identity documents never reach a model

Status: accepted, 2026-12-31.

## Decision

- Files and their fields are encrypted with AES-256-GCM. The key comes from a passphrase through scrypt and is stored nowhere. The vault locks after ten minutes.
- "What is my PAN?" is recognised by rules and answered by the vault. The answer is not part of the chat, is hidden again after 45 seconds, and is never logged.
- Aadhaar numbers must pass their check digit, so a misread one is refused.

## Why

A model does not need to see a number to look it up, and what it never sees it cannot repeat, log or send.

## Limits

A forgotten passphrase cannot be recovered. While the vault is open, a program running as the owner could read this process.
