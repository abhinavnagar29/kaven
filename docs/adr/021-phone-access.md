# ADR 021: TRAVO reachable from the owner's phone, on his own Wi-Fi only

Status: accepted, 2026-12-24. Set up live; reachability from an actual phone not yet confirmed (tested from
the laptop itself, against its own LAN address).

## Decision

- `TRAVO_API_HOST=0.0.0.0` (was `127.0.0.1`) binds the API to every network interface, not just loopback.
  `ops/scripts/start-api.ps1` now reads host/port from `.env` instead of hardcoding `127.0.0.1` (it had to:
  the old script could not have opened this even if the setting changed). It refuses to start non-loopback
  without `TRAVO_AUTH_PASSWORD` set, on top of the same check already in `core/config.py`.
- `TRAVO_EXTRA_HOSTS` adds the laptop's LAN IP(s) to `TrustedHostMiddleware`'s allowed list, so a phone's
  request (`Host: 10.51.239.33:8000`) is not refused at the network layer before auth even runs.
- The model server and database stay on `127.0.0.1`: only the API needs to be reachable from the phone, and
  they're only ever called by the API itself, on this machine.
- This depends entirely on ADR 020's password: `TRAVO_AUTH_PASSWORD` must be set first, or anyone on the Wi-Fi
  reaches the whole agent, including its terminal and browser.

## How the owner uses it

Phone, same Wi-Fi as the laptop, browser: `http://10.51.239.33:8000` (his laptop's current Wi-Fi address).
If his router ever reassigns that address, update `TRAVO_EXTRA_HOSTS` in `.env` to the new one.

## Limits

- LAN only, not the internet: this only works on the same Wi-Fi, by design -- no port forwarding, no public
  exposure. Using it away from home needs a different approach (e.g. a VPN back to the home network).
- The laptop must be awake and TRAVO running for the phone to reach it.
- DHCP can change the LAN IP; `TRAVO_EXTRA_HOSTS` then needs updating by hand.
