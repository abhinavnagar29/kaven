# ADR 004: PostgreSQL as the only datastore

Status: accepted, 2026-12-20

## Decision

Records, vectors (pgvector), full-text search, audit log and job queue all live in one PostgreSQL database.

## Why

One system to secure, back up and understand.

## Revisit when

A measured performance limit.
