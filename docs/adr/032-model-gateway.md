# ADR 032: One gateway in front of every model

Status: accepted, 2026-12-31.

## Decision

- Routes are tried in order. Before the first word a route may fail and the next takes over; after it, never.
- One retry, only for errors where it can help, honouring `retry-after`. Three failures rest a route for 30 seconds, then one request tests it.
- Time to first token, total time, tokens and cost of every attempt are logged. `GET /models/stats` shows p50 and p95.
- Only identical questions are answered from the cache.

## Why

Switching models in the middle of an answer would join two different answers. Semantic caching was left out: "tasks due today" and "tasks due tomorrow" are nearly the same vector and need different answers.

## Limits

Costs are known only for models whose price is set.
