# ADR 036: Install apps and change settings from data, not from guesses

Status: accepted, 2026-12-31.

## Decision

- Package names, settings and fixes are tables. The model says what it wants; code decides the command, checks it against the package sources, and shows it.
- On Linux the system's own window asks for the password. TRAVO never sees it.
- A refusal is final. Trying another way to the same thing is refused in code, and a second refusal ends the job.

## Why

In a test with the real model, one refused volume change was followed by eight more attempts with other commands.

## Limits

The Windows commands are covered by tests of what would be run, not by runs on Windows.
