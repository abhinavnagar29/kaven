# ADR 002: Qwen3.5 family: 4B primary, 2B fallback

Status: accepted, 2026-12-20

## Decision

Start with Qwen3.5 4B at Q4_K_M; keep 2B as the fallback. Final choice by TRAVO's own eval set in Milestone 1.

## Why

Strongest small models available (Dec 2026), Apache 2.0, one family across sizes so data and evals transfer.

## Revisit when

After the Milestone 1 bake-off, or when a better small model appears.
