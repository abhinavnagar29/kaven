# ADR 038: Explain code with line numbers that are checked

Status: accepted, 2026-12-31.

## Decision

- Code is cut into functions; search picks the ones that matter for the question; the model explains those next to an outline of the rest.
- References to lines the model was not shown are removed from the answer.

## Why

A reference that leads to the wrong line is worse than none.

## Limits

Up to 600 source files.
