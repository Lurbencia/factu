"""Clave, pedido de certificado y firma para ARCA, sin depender del programa openssl."""
from __future__ import annotations

import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID


def _clave(ruta: Path):
    return serialization.load_pem_private_key(Path(ruta).read_bytes(), password=None)


def crear_clave(ruta: Path) -> None:
    """Falla si ya existe: pisarla invalida los certificados."""
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)


def pedido_certificado(ruta_clave: Path, razon_social: str, cuit: int) -> str:
    nombre = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, razon_social[:64]),
        x509.NameAttribute(NameOID.COMMON_NAME, "facturae"),
        x509.NameAttribute(NameOID.SERIAL_NUMBER, f"CUIT {cuit}"),
    ])
    csr = x509.CertificateSigningRequestBuilder().subject_name(nombre).sign(_clave(ruta_clave), hashes.SHA256())
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def corresponde(pem: str, ruta_clave: Path) -> bool:
    """¿El certificado se pidió con esta clave? ValueError si no es un certificado."""
    publica = x509.load_pem_x509_certificate(pem.strip().encode()).public_key()
    return publica.public_numbers() == _clave(ruta_clave).public_key().public_numbers()


def a_pem(contenido: bytes) -> str:
    """Certificado en texto (PEM), venga como texto o binario (DER). ValueError si no es uno."""
    try:
        cert = x509.load_pem_x509_certificate(contenido.strip())
    except ValueError:
        cert = x509.load_der_x509_certificate(contenido)
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def entorno_de(pem: str) -> str:
    """ARCA firma los de prueba como «Computadores Test» y los reales como «Computadores»."""
    emisor = x509.load_pem_x509_certificate(pem.encode()).issuer.rfc4514_string()
    return "homo" if "Test" in emisor else "prod"


def firmar(texto: str, ruta_cert: Path, ruta_clave: Path) -> bytes:
    """CMS en DER con el contenido adentro, que es lo que pide WSAA."""
    cert = x509.load_pem_x509_certificate(Path(ruta_cert).read_bytes())
    return (pkcs7.PKCS7SignatureBuilder()
            .set_data(texto.encode("utf-8"))
            .add_signer(cert, _clave(ruta_clave), hashes.SHA256())
            .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary]))
