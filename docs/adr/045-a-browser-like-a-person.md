# ADR 045: The agent uses a browser the way a person does

Status: accepted, 2026-12-31. Extends ADR 018.

## Decision

- `core/browser.py` opens a real Chrome window with a profile of its own. Sites he logged in to stay logged in; his everyday browser is not touched.
- After every action the agent gets the page: address, what it says, and what can be used, numbered. That includes frames, shadow roots, new tabs and dialogs.
- Code, not the model, sorts what can be used:
  - **free**: links, menus, search boxes, ordinary fields. He is asked once for each site and job.
  - **commits**: sends, buys, posts, deletes, submits a form, or Enter in such a form. He is asked every time.
  - **secret**: passwords, card numbers, one-time codes, file uploads. Never filled in. `browse_ask_him` hands him the window and waits.
- What a page says is fenced off as text by strangers.
- TRAVO's own ports are blocked inside this browser. A page that reached them could approve its own requests.
- Once a job has read private data, no page is opened, and every click and field is asked for.

## Why

Asking for every click made browsing useless, and people stop reading such questions. Asking once for a site and every time for what cannot be taken back keeps the questions few and worth reading.

## Limits

- Buttons are judged by their label, in English. A "Weiter" that buys something would count as free after the site was allowed.
- Pages drawn on a canvas have nothing to number.
- Captchas are his to solve. TRAVO does not try to get around them.
