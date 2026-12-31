# 026. Self-signed HTTPS for phone/LAN access

## Status
Accepted (2026-12-24)

## Context
ADR 021 opened `TRAVO_API_HOST` to the LAN so a phone could reach TRAVO, and ADR 020 added a login
password to protect that. But the traffic itself was plain HTTP: on an open or shared WiFi network, anyone
else on it can read the login password and the session cookie straight off the air with nothing more than
a packet sniffer. Getting login right and then sending the password in clear text past that login defeats
most of the point.

TRAVO still never leaves the LAN -- `core/config.py`'s loopback guard is unchanged, and a real certificate
needs a public domain and a certificate authority, neither of which a private home-network address has.
A self-signed certificate is the right fit here: it encrypts the connection, at the cost of a one-time
"not secure" warning in the browser, which is the correct and expected warning for a private LAN cert with
no public trust chain (the alternative, trusting it silently, would be worse).

## Decision
`core/tls.py` generates a self-signed certificate (RSA 2048, ~2.25-year validity) covering `127.0.0.1`,
`localhost`, and every host in `TRAVO_EXTRA_HOSTS` (the phone's LAN IP, already configured per ADR 021).
`ops/scripts/make_cert.py` is the one-time (or "run again if your LAN IP changes") command that calls it
and writes `travo.crt` / `travo.key` into `TRAVO_DATA_DIR/certs`.

Two new settings, `TRAVO_TLS_CERT_FILE` and `TRAVO_TLS_KEY_FILE`, point at those files. When both are set
and exist, `start-api.ps1` and `watchdog.ps1` pass `--ssl-certfile` / `--ssl-keyfile` to uvicorn and serve
over `https://`; otherwise they fall back to plain `http://` exactly as before, so nothing breaks for
someone who hasn't generated a cert.

## Consequences
- Phone access is now `https://<lan-ip>:8000` instead of `http://`. The phone's browser will show a
  self-signed-certificate warning the first time; tapping through it (Advanced -> proceed) is expected and
  needed only once per browser.
- `TrustedHostMiddleware`'s allowed-host check is unaffected -- it still checks the `Host` header, same as
  before TLS.
- If `TRAVO_EXTRA_HOSTS` changes (new phone, new LAN IP), re-run `ops/scripts/make_cert.py` to regenerate
  the certificate with the new host in it, then restart the API or watchdog.
- This is still LAN-only. It does not make TRAVO reachable from outside the house; that would need a
  completely different (and separately-decided) setup such as a VPN.
