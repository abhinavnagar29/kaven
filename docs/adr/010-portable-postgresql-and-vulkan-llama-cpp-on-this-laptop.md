# ADR 010: Portable PostgreSQL and the Vulkan llama.cpp build on this laptop

Status: accepted, 2026-12-21. Amends ADR 008 (Docker Desktop) and ADR 003 (CUDA build).

## Decision

- PostgreSQL 18.7 runs from the official EnterpriseDB Windows binaries in `TRAVO-data\postgresql`, as a user process
  on 127.0.0.1 with data in `TRAVO-data\pgdata`. `ops\scripts\start-db.ps1` uses it when present and falls back to
  Docker Compose otherwise.
- llama.cpp runs from the official Vulkan build (release b13549). `start-model.ps1` loads only the NVIDIA Vulkan
  driver (`VK_LOADER_DRIVERS_SELECT=*nv*`) and no implicit layers, because the AMD iGPU driver and the
  graphics-switching layers make Vulkan start-up hang on this laptop.

## Why

- C: had 7.2 GB free and WSL was not installed. Docker Desktop needs admin rights, a restart and several GB on C:.
  The portable server needs none of that, and the data stays on D:.
- The NVIDIA driver (472.19) is too old for the CUDA 12 build. Vulkan works with it: the 4B model runs fully on the
  GPU at about 28 tok/s.

## Costs

- pgvector is not included. Vector search (Milestone 1 step 6 follow-up) needs pgvector: either a Windows build of
  the extension or a move to Docker at that point.
- No automatic start: `RUN-TRAVO.cmd` starts the database; `ops\scripts\stop-db.ps1` stops it.

## Revisit when

Vector search is built, the NVIDIA driver is updated (compare CUDA vs Vulkan speed), or C: gets more free space.
