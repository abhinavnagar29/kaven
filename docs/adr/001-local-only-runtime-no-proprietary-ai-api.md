# ADR 001: Local-only runtime, no proprietary AI API

Status: accepted, 2026-12-20

## Decision

All inference, storage and processing run on the owner's machine. No proprietary model API is ever a runtime dependency. Cloud GPUs may be rented later for training only, with curated data, deleted after each run.

## Why

Privacy and sovereignty are founding requirements.

## Revisit when

Never as a mandatory dependency.
