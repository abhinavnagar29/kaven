# ADR 009: Static HTML Control Centre for Milestone 1

Status: accepted, 2026-12-20

## Decision

The Milestone 1 Control Centre is one self-contained page, `ui/index.html` (plain HTML, CSS and JavaScript),
served by the FastAPI app at `/`. React + TypeScript + Vite is postponed until the UI needs components that
justify a build step (memory viewer, training dashboards).

## Why

No Node.js toolchain or build step to install and keep updated on Windows; nothing to download from a CDN, so
the page works offline; one process serves both API and UI. The page is small enough to replace wholesale later.

## Revisit when

Phase 2 memory controls or a second complex screen are started.
