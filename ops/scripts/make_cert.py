"""Generate a self-signed TLS cert for TRAVO's API, covering your phone's LAN IP (ADR 026).

Run once, or again whenever TRAVO_EXTRA_HOSTS changes:
    uv run python ops/scripts/make_cert.py
Then add the two printed lines to .env and restart the API (or the watchdog).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # run from anywhere without PYTHONPATH

from core.config import get_settings  # noqa: E402
from core.tls import generate_self_signed_cert  # noqa: E402


def main() -> None:
    settings = get_settings()
    hosts = [h.strip() for h in settings.extra_hosts.split(",") if h.strip()]
    cert_pem, key_pem = generate_self_signed_cert(hosts)

    certs_dir = settings.data_dir / "certs"
    certs_dir.mkdir(parents=True, exist_ok=True)
    cert_path = certs_dir / "travo.crt"
    key_path = certs_dir / "travo.key"
    cert_path.write_bytes(cert_pem)
    key_path.write_bytes(key_pem)

    print(f"Wrote {cert_path}")
    print(f"Wrote {key_path}")
    print()
    print("Add to .env:")
    print(f"TRAVO_TLS_CERT_FILE={cert_path}")
    print(f"TRAVO_TLS_KEY_FILE={key_path}")
    print()
    print("Your phone's browser will show a 'not secure' / self-signed warning the first time you open")
    print("https://<your-lan-ip>:8000 -- that's expected, there is no public certificate authority for a")
    print("private LAN name. Tap through it (Advanced -> proceed anyway). The connection is still")
    print("encrypted; only the public trust chain is missing.")


if __name__ == "__main__":
    main()
