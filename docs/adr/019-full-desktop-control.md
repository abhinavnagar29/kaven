# ADR 019: Full desktop control, by name not by vision, every click approved

Status: accepted, 2026-12-24.

## Context

The owner asked for the agent to control his whole screen, not just a browser tab, and chose "approve every
click" over unattended clicking when asked directly.

## Decision

- `core/desktop.py` drives Windows UI Automation (`pywinauto`), not a screenshot: Qwen3.5 here is a text model
  with no vision, so it cannot read a picture of the screen. Elements are listed by name and role instead
  (`desktop_find` → `#N <role> name`), exactly like `core/browser.py`'s refs for a web page.
- `desktop_list_windows`, `desktop_focus`, `desktop_find` are free to run but count as reading private data
  (`PRIVATE_TOOLS`): once used, `web_search`/`browse_open` close for that job, same reasoning as `list_tasks` or
  `read_file` (ADR 015) -- a window can hold anything, an email, a chat, a bank page.
- `desktop_click` and `desktop_type` **always wait for his Approve click**, through the same `_approve_then()`
  used for `run_command` and `browse_click` (ADR 017, ADR 018). He is shown the element's role and text
  (`desktop.describe()`), and which window it is in, before approving.
- Each click/type is capped at 20 seconds (`DESKTOP_TIMEOUT_S`) so a frozen window cannot hang the whole job.

## Why this shape, not screenshots + vision

A vision model would let TRAVO reason about layout the way a person does, but this local model does not have
that. Reading the accessibility tree is actually more reliable for a small model than pixel reasoning would be,
and needs no new model or GPU budget.

## Why approval, not live unattended clicking

Desktop control reaches every open window, not one browser tab: email, banking, other accounts, anything open.
An unattended click, from a small model that also reads untrusted web pages, could confirm a dialog, send
something or delete something with no chance to stop it. Approval is the only real control point, so the
description shown before each click matters: read it, don't just click Approve on reflex.

## Limits

- No vision: an element with no name or value (an icon with no label) cannot be described or found.
- `click_input()`/`type_keys()` can still reach anything in the focused window, including something destructive,
  if the owner approves it without reading what it is.
- A timed-out action may leave a background thread still running briefly; it cannot be force-killed like a
  terminal command (ADR 017) can.
- Only the focused window is visible to `desktop_find`; it does not search every open window at once.
