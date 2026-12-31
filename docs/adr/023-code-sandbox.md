# ADR 023: A throwaway folder for code the agent writes, approved before it runs

Status: superseded by ADR 029. First accepted, 2026-12-24.

## Decision

- `core/sandbox.py`: `run()` writes the agent's Python to `main.py` in a fresh temp folder (outside the repo
  and the workspace), runs it with `python -I` (isolated: no user site-packages, no inherited `PYTHONPATH`)
  and a 30-second cap, and deletes the folder afterward regardless of outcome. `TRAVO_*` secrets are stripped
  from its environment, same as `core/terminal.py`.
- Wired into the agent as `run_code` (`core/agent.py`): content = the code, always waits for the owner's
  Approve click (`_approve_then`, the same mechanism as `run_command`, `browse_click`, `desktop_click`), and
  closes web search afterward, since its output counts as his data (`PRIVATE_TOOLS`).

## Why "sandbox" means this, not a container

This is a resource and file-location limit, not a security boundary: the code still runs with the owner's own
Windows permissions, so it can still read or write anything his account can reach, given a path. A real
container (Docker) was already ruled out for this laptop on disk-space grounds (ADR 010). What this does
buy: the code starts in an empty folder with nothing of his in it, cannot linger after the call returns, and
cannot be mistaken for something that landed in his workspace.

## Limits

- Not an isolation boundary: approve code the same way a terminal command is approved -- by reading it first.
- No network restriction: the code can still make outbound connections if it wants to.
- Whatever Python packages are already in TRAVO's own environment are available to it; nothing beyond that is
  installed automatically.
