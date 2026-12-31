# ADR 030: The coding agent works on a copy; the owner approves one diff

Status: accepted, 2026-12-31.

## Decision

- The agent gets four tools: search, read, edit (exact text, must match once) and run. It never touches the real project.
- After every edit the last command is run again by the loop, not by the model. A version of the files that already failed is refused.
- It cannot finish while a command has not succeeded since the last edit. That is checked by code.
- Applying the diff takes one click, and is refused if any of those files changed in the meantime.

## Why

Reading recorded runs showed the same failures again and again: editing five times without looking, going back and forth between two wrong versions, and declaring success. A bigger model would do these less often. A better loop makes them impossible.

## Limits

Projects over 20 MB or 2,000 files are refused. Deleting files is not supported.
