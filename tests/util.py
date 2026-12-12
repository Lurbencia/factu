"""Certificados descartables para las pruebas."""
import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

import firmas


def certificado(ruta_clave) -> str:
    """Autofirmado con esa clave (la crea si no existe)."""
    if not ruta_clave.exists():
        firmas.crear_clave(ruta_clave)
    clave = serialization.load_pem_private_key(ruta_clave.read_bytes(), password=None)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "prueba")])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(clave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(ahora)
            .not_valid_after(ahora + datetime.timedelta(days=1)).sign(clave, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()
