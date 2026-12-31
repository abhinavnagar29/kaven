# ADR 017: The agent has the terminal, one approved command at a time

Status: accepted, 2026-12-24.

## Context

The owner asked for the agent to have full access to his terminal.

## Decision

- `run_command` accepts any PowerShell command. It runs as his Windows user (no elevation by TRAVO), starting in
  the workspace folder, for at most 90 seconds.
- **Each command waits for him to click Approve** on the exact text shown. Unanswered after 10 minutes means no.
- Commands with hidden characters or over 600 characters are refused. `TRAVO_*` variables are not passed on.
- The API answers only to local host names, so a website cannot reach it by pointing its name at 127.0.0.1.

## Why the click

The model is small and reads web pages that may carry instructions. With unattended commands, one bad step
could delete files or send them elsewhere. The click is the only control, so read the command before approving.

## Limits

An approved command can do anything his account can, including reading `.env`. A timed-out command may leave
child processes running. Any program already on this PC can call the local API.
