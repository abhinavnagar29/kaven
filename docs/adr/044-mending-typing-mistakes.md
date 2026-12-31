# ADR 044: Mend typing mistakes before deciding what a message is about

Status: accepted, 2026-12-31.

## Decision

Words close to one of about 80 deciding words ("resturants", "instal", "wheather") are mended, only for routing. The model and the searches get the original text.

## Why

Of 96 messages written the way the owner writes, 24 went to the wrong place. After the change, 60 of 69 new ones went right at once; the other nine were then fixed, and all 165 are tests.

## Limits

Rules, so an unusual wording can still land in plain chat.
