"""Self-signed TLS certificate for LAN/phone access over HTTPS (ADR 026).

TRAVO never leaves the LAN (core/config.py's loopback guard still applies), but phone traffic to an
`http://` address is plaintext on the WiFi -- anyone else on that network can read the login password and
the session cookie off the air. A self-signed cert still encrypts that, at the cost of a one-time "not
secure" warning in the phone's browser (there is no public certificate authority for a private LAN name).
"""
from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

VALID_DAYS = 825  # under the ~2-year cap most browsers accept for a leaf certificate


def generate_self_signed_cert(hosts: list[str]) -> tuple[bytes, bytes]:
    """A (cert_pem, key_pem) pair covering 127.0.0.1, localhost, and the given extra hosts/IPs."""
    names = {"127.0.0.1", "localhost", *hosts}
    san: list[x509.GeneralName] = []
    for name in sorted(names):
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            san.append(x509.DNSName(name))

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "travo.local")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def generate_private_authority(names: list[str]) -> tuple[bytes, bytes, bytes]:
    """(authority certificate for the phone to trust, server certificate, server key), for these names and addresses only.

    A phone only allows GPS and working offline on a page it fully trusts. Its owner can trust an authority of his
    own, and then whoever holds that authority's key could imitate any website to him. So the key is thrown away here,
    straight after signing this one certificate.
    """
    now, end = datetime.now(timezone.utc) - timedelta(days=1), datetime.now(timezone.utc) + timedelta(days=VALID_DAYS - 2)
    san: list[x509.GeneralName] = []
    for name in dict.fromkeys(names):
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            san.append(x509.DNSName(name))
    authority_key, key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TRAVO on my laptop")])

    def certificate(subject: x509.Name, public_key, is_authority: bool) -> x509.CertificateBuilder:  # noqa: ANN001
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public_key).serial_number(x509.random_serial_number())
                .not_valid_before(now).not_valid_after(end).add_extension(x509.BasicConstraints(ca=is_authority, path_length=0 if is_authority else None), critical=True))

    authority = certificate(issuer, authority_key.public_key(), True).add_extension(
        x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False,
                      key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True).sign(authority_key, hashes.SHA256())
    server = (certificate(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]), key.public_key(), False)
              .add_extension(x509.SubjectAlternativeName(san), critical=False)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False).sign(authority_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    return authority.public_bytes(pem), server.public_bytes(pem), key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
