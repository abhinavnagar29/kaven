# ADR 018: The agent gets one visible browser tab, clicks need approval

Status: accepted, 2026-12-24. Not yet run live (Playwright's browser download was slow; see progress.md).

## Context

The owner asked for web navigation and scraping, and separately for full desktop/cursor control (ADR 019 covers
that; this one is just the browser).

## Decision

- `core/browser.py` drives one visible (non-headless) Chromium tab via Playwright, so the owner can watch it.
- `browse_open`, `browse_read`, `browse_find` cost nothing: opening a page and reading it is free, same as
  `web_search`. `browse_open` closes once the job has read private data, for the same reason `web_search` does
  (ADR 015): a page read afterwards could otherwise carry an instruction straight back out as a URL.
- `browse_click` and `browse_type` **always wait for his Approve click**, generalising the same mechanism built
  for `run_command` (ADR 017) -- `core/agent.py`'s `_approve_then()` now backs both. He is shown what the element
  actually is (`browser.describe()`), not just its reference number.
- Elements are referenced as `#N` from the last `browse_find`, not CSS selectors the model might invent.

## Why

A page is untrusted text the model reads, same as a search result. Clicking is the one of its actions with real
consequences (a form, a login, a purchase, a delete), so it gets the same gate as a terminal command.

## Limits

- One tab only; a job cannot work two pages at once.
- `describe()` reads innerText/value/placeholder, which can be wrong or missing for an unusual element: read the
  shown description before approving, not just the ref.
- No CAPTCHA handling, no file uploads/downloads, no new browser tabs a page opens itself.
