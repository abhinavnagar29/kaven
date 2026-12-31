# ADR 020: One password, required only once TRAVO can be reached off this laptop

Status: accepted, 2026-12-24.

## Context

The owner asked for TRAVO on his phone. TRAVO has never had a login -- it never needed one while bound to
127.0.0.1, where only this laptop could reach it. Phone access means opening it to the home Wi-Fi (ADR 021),
where anyone on that network could otherwise reach the Control Centre, the agent, its terminal and browser,
with no check at all.

## Decision

- `core/auth.py`: a single password, set by the owner himself in `.env` (`TRAVO_AUTH_PASSWORD`), never chosen or
  typed by me. Compared with `hmac.compare_digest`; a 30-day session cookie on success.
- **`TRAVO_AUTH_PASSWORD` unset: no login, exactly as before.** This only engages once he sets one.
- A middleware (`api/main.py`) checks every request once a password is set: a browser request with no valid
  cookie gets the login page; an API call gets a 401. `/login` itself is the one open path.
- 8 wrong attempts from one client locks it out for 15 minutes.

## Why a password, not accounts

TRAVO is single-user. A password is the whole access control it needs; building real accounts would be
unused complexity.

## Limits

- Plain HTTP, not HTTPS: fine on a trusted home Wi-Fi, not on a public/shared one. The password and session
  cookie would be readable in cleartext by anything else on that network.
- No CSRF token; `samesite=lax` on the cookie is the only mitigation for the approve/click/write routes.
- Losing the password means editing `.env` directly (no reset flow) -- reasonable for a single owner.
