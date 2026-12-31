# 025. A watchdog restarts the model server and API if either one dies

## Status
Accepted (2026-12-24)

## Context
Until now, running TRAVO meant starting `start-model.ps1` and `start-api.ps1` in two separate terminal
windows (or via `RUN-TRAVO.cmd`, which did the same thing under the hood). If either process crashed, hung,
or was closed by accident, TRAVO silently stopped working until someone noticed and restarted it by hand.
That is not "reliable" for something meant to be an everyday assistant, especially once the phone is
depending on it being up.

## Decision
`ops/scripts/watchdog.ps1` starts both the model server (real model, or the rule-based stub if no real
model file is configured, matching the choice `RUN-TRAVO.cmd` already made) and the API as child processes
it owns, then polls each one's `/health` every 15 seconds (`-IntervalSec`). A process that has exited, or
one that fails 3 health checks in a row (`-MissThreshold`), is killed as a whole process tree (`taskkill
/T /F`, since `uv run` and `llama-server` can have their own children) and restarted.

Restarts are capped at 5 within any 10-minute window per process (`-MaxRestarts` / `-WindowMinutes`). A
process that keeps crashing in a way a restart can't fix (bad config, port already in use, out of VRAM)
would otherwise loop forever and spam the log; past the cap the watchdog stops trying that one process,
logs why once, and keeps the other one running and keeps logging.

Each (re)start gets a grace period before health checks start counting against it -- 60 seconds for the
model server (loading a 4B GGUF and uploading it to VRAM takes a while) and 20 seconds for the API -- so
normal startup time is never mistaken for a crash.

`RUN-TRAVO.cmd` now launches the watchdog instead of two separate windows; its own fallback logic for
"real model vs. stub" moved into the watchdog so there is one place that decides it.

Everything is logged to `TRAVO-data/logs/watchdog.log`, plus each process's own stdout/stderr to
`model-server.log` / `api.log` (and `.err` siblings), so a crash leaves a trace instead of just going quiet.

## Consequences
- One window to keep open instead of two; closing it (or Ctrl+C) stops both children cleanly.
- A crash is now self-healing within ~15-30 seconds instead of silent until someone notices.
- The database is unaffected: it is started separately by `start-db.ps1` (PostgreSQL manages its own
  process lifetime once started, so it did not need the same treatment) and the watchdog's `/health` check
  does report its status, just doesn't try to restart it.
- `/health` had to be reachable without logging in (previously, once `TRAVO_AUTH_PASSWORD` is set, every
  route needed a session cookie). It reports only `ok`/`unreachable` for each component, no other data, so
  exempting it from `enforce_login` in `api/main.py` does not expose anything a watchdog or a quick glance
  at the Control Centre's three status dots wasn't already going to show.
