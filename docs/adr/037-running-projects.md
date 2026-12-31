# ADR 037: Run any project from its own files

Status: accepted, 2026-12-31.

## Decision

- `core/project.py` works out install, start and test commands from package.json, requirements, CMake, Cargo and others, and quotes the README's commands beside them.
- All commands are shown once, then run in order. Servers stay up until stopped.

## Why

The files are right more often than a model's idea of them.

## Limits

A project runs with the owner's permissions. The approval says so.
