# ADR 042: The way to do a job is data, and what happens after a failure is code

Status: accepted, 2026-12-31.

## Decision

- `core/playbooks.py` has a first way, a check and a second way for each kind of job. The matching page is put into the prompt.
- After one failure the model is told to read the error, after two it gets the second way, after three it is told to get help.

- A job is shown only the actions that fit it, 7 to 14 of 41, and can ask for others. With all of them in view, everyday tasks fell from 7 to 6 of 10; with a choice made for it, 9.

## Why

A small model knows these steps when told and forgets them when not.

## Limits

Matched by words, so an unusual request may get no page.
