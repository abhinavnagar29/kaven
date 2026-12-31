# ADR 035: Finding, converting and changing files

Status: accepted, 2026-12-31.

## Decision

- Finding, reading, opening documents and converting need no click, because nothing existing changes.
- Editing, moving, copying and deleting show exactly what will happen and wait. Edits are backed up, deleting means the trash, nothing is overwritten.
- Files that hold keys or passwords are never listed or read. Programs and scripts are never opened.

## Why

The rule is about what can be undone, not about which tool is used.

## Limits

Editing covers plain text and .docx. PDFs must be converted first.
