from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from core.tls import generate_self_signed_cert


def test_generate_self_signed_cert_covers_loopback_and_extra_hosts():
    cert_pem, key_pem = generate_self_signed_cert(["192.168.1.50", "my-laptop"])

    cert = x509.load_pem_x509_certificate(cert_pem)
    key = serialization.load_pem_private_key(key_pem, password=None)
    assert isinstance(key, rsa.RSAPrivateKey)

    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ip_names = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
    dns_names = set(san.get_values_for_type(x509.DNSName))
    assert "127.0.0.1" in ip_names
    assert "192.168.1.50" in ip_names
    assert "localhost" in dns_names
    assert "my-laptop" in dns_names


def test_generate_self_signed_cert_with_no_extra_hosts():
    cert_pem, _ = generate_self_signed_cert([])
    cert = x509.load_pem_x509_certificate(cert_pem)
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ip_names = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
    assert ip_names == {"127.0.0.1"}
