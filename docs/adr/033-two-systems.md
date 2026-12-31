# ADR 033: One code base for Ubuntu and Windows, and a terminal on both

Status: accepted, 2026-12-31.

## Decision

- `core/system.py` tells the model which system it is on and how commands differ. Commands come from a table (`core/commands.py`), not from the model's memory.
- `ops/travo` starts everything on Linux with systemd user units; the PowerShell scripts do it on Windows. Settings that differ on Linux live in `.env.linux`.
- The Terminal runs the owner's own commands in bash or PowerShell. It accepts requests only from TRAVO's own page.

## Why

A small model mixes the two systems up. Looking the command up costs nothing and is right.

## Limits

The terminal has no keyboard input for running programs, so editors and `sudo` belong in a real one.
