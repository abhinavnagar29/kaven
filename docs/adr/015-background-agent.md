# ADR 015: A background agent on the local model with a few narrow tools

Status: accepted, 2026-12-24.

## Context

The owner wants to give TRAVO a job and get the result when it is finished, and chose the local model over DeepSeek.

## Decision

- `core/agent.py` runs a loop: the local model returns one JSON step, TRAVO runs the tool, at most 30 steps. Errors and unreadable
  steps are retried, three repeats in a row stop the job, and the first "finish" is answered with a self-check.
  `POST /agent` starts it in the background, `GET /agent/{id}` reports progress. One job at a time.
- Tools: web search, list open tasks, search stored records, list, read and create files in
  `TRAVO_DATA_DIR/workspace` (.md .txt .csv .json only).
- No commands, no deleting, no overwriting, no messages, no money. Adding any such power needs its own decision.
- After a job reads tasks, records or files it cannot search the web, so a page it read cannot make it send
  private data out in a query. The goal the owner typed can still appear in a query.
- Every job and its steps are saved in `TRAVO_DATA_DIR/logs/agent/`.

## Limits

A 4B model loses track on long or vague jobs and can report more than it did. Check the listed steps and files.
