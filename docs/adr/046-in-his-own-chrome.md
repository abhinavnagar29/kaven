# ADR 046: TRAVO can work in his own Chrome

Status: accepted, 2026-12-31. Extends ADR 045.

## Context

The separate window of ADR 045 has none of his logins. Since version 136 Chrome ignores the debugging port for a person's real profile, so an extension is the way in.

## Decision

- `extension/` connects to TRAVO on this computer and passes on commands for tabs. `core/chrome.py` plays the browser towards Playwright, so everything in `core/browser.py` works unchanged.
- The extension touches only the tabs in the orange TRAVO group: those TRAVO opened, those opened from them, and those he handed over. This is checked in the extension, not only by TRAVO.
- Cookies cannot be read through it.
- He is asked once for each site; the answer holds for later jobs (`ops/travo chrome forget` clears it). Sending, buying, posting and deleting are asked for every time. On banks and payment sites every click is. Passwords, cards and codes stay his.
- While a job runs, Chrome shows its yellow bar. Cancel on it, or the extension's button, stops the job's use of the browser, and it does not go on in another window.
- The server accepts the extension by its origin, which a web page cannot forge, and Playwright by a secret that works once.
- Research still reads strangers' pages in a separate browser without logins.

## Limits

- A page he allowed can still try to talk the model into something. What it can reach is his allowed sites; what it cannot do without a click is send, buy, post or delete.
- An allowed site can receive what the job types into its search box.
- Buttons are judged by their label, in English.
- One browser at a time. Chrome-family browsers only.
