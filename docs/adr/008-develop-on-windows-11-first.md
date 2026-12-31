# ADR 008: Develop on Windows 11 first

Status: extended by ADR 033. First accepted, 2026-12-20

## Decision

Windows is the primary development OS. Python and llama.cpp run natively; PostgreSQL runs in Docker Desktop (WSL2). Code stays OS-neutral so Ubuntu or a Linux server works later without changes.

## Why

The owner works in Windows day to day; native CUDA builds of llama.cpp run on Windows; Docker isolates the one Linux-only piece.

## Revisit when

Phase 4 training (Linux tooling is smoother) or Phase 6 server deployment.
