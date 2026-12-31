# ADR 006: The LLM proposes, code writes

Status: accepted, 2026-12-20

## Decision

Model output becomes a JSON proposal validated against a schema; deterministic code applies it and logs a change.

## Why

Reliability and auditability.

## Revisit when

Never.
