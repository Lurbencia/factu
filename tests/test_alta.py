"""Autocompletar desde una factura, certificado en Descargas y punto de venta. Sin red."""
import base64, shutil, sys, tempfile, unittest
from pathlib import Path

from reportlab.pdfgen import canvas

AQUI = Path(__file__).resolve().parent
sys.path[:0] = [str(AQUI.parent), str(AQUI)]
import app_web, configuracion, firmas, leer_factura, util
import emitir_factura_e as fe


def factura_de_arca(ruta: Path) -> bytes:
    """Imita el diseño de Comprobantes en línea, con datos inventados."""
    c = canvas.Canvas(str(ruta))
    escribir = lambda x, y, t: c.drawString(x, y, t)
    escribir(334, 749, "Compr. Nro:"); escribir(396, 749, "00002-00000004")
    escribir(24, 726, "Razón Social:"); escribir(100, 726, "ANA EJEMPLO")
    escribir(334, 716, "CUIT:"); escribir(364, 716, "20-00000000-1")
    escribir(334, 704, "Ingresos Brutos:"); escribir(419, 704, "Exento")
    escribir(24, 702, "Domicilio Comercial:"); escribir(130, 702, "Calle Falsa 123 - Centro,")
    escribir(130, 692, "Córdoba")
    escribir(334, 692, "Fecha de Inicio de Actividades:"); escribir(484, 692, "01/03/2023")
    escribir(24, 677, "Condición frente al IVA: Responsable Monotributo")
    # Datos del cliente, más abajo: no se tienen que confundir con los tuyos.
    escribir(24, 640, "CUIT:"); escribir(60, 640, "30000000007")
    escribir(24, 626, "Condición frente al IVA: IVA Responsable Inscripto")
    c.save()
    return ruta.read_bytes()


class Alta(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        fe.BASE, anterior = self.dir, fe.BASE
        self.addCleanup(setattr, fe, "BASE", anterior)
        self.s = app_web.Servicio(self.dir)
        self.s.descargas = self.dir / "Descargas"
        self.s.descargas.mkdir()

    def configurar(self, **extra):
        datos = {"cuit": "20000000001", "razon_social": "Ana", "domicilio": "Calle 1", "ingresos_brutos": "1",
                 "inicio_actividades": "01/01/2024", "condicion_iva": "Responsable Monotributo",
                 "carpeta": str(self.dir / "pdf"), "entorno": "prod"} | extra
        return self.s.guardar_ajustes(datos)

    def test_lee_tus_datos_y_no_los_del_cliente(self):
        d = leer_factura.leer(factura_de_arca(self.dir / "f.pdf"))
        self.assertEqual(d, {
            "razon_social": "ANA EJEMPLO", "cuit": "20000000001", "ingresos_brutos": "Exento",
            "domicilio": "Calle Falsa 123 - Centro, Córdoba", "inicio_actividades": "01/03/2023",
            "condicion_iva": "Responsable Monotributo", "punto_venta_usado": 2})

    def test_leer_desde_la_app(self):
        pdf = base64.b64encode(factura_de_arca(self.dir / "f.pdf")).decode()
        self.assertEqual(self.s.leer_factura({"pdf": pdf})["razon_social"], "ANA EJEMPLO")
        for malo in ("no es base64!", base64.b64encode(b"hola").decode()):
            with self.assertRaises(fe.Freno):
                self.s.leer_factura({"pdf": malo})
        vacio = self.dir / "vacio.pdf"
        canvas.Canvas(str(vacio)).save()
        with self.assertRaises(fe.Freno):
            self.s.leer_factura({"pdf": base64.b64encode(vacio.read_bytes()).decode()})

    def test_punto_de_venta_despues(self):
        self.assertEqual(self.configurar()["punto_venta"], 0)
        app = self.s.app("prod")
        with self.assertRaises(fe.Freno):
            app.armar(fe.Decimal("1"), "2026-12-12", {"nombre": "x"})
        self.assertEqual(self.s.elegir_punto({"punto_venta": "4"})["punto_venta"], 4)
        self.assertEqual(app_web.Servicio(self.dir).cfg["arca"]["punto_venta"], 4)
        with self.assertRaises(fe.Freno):
            self.s.elegir_punto({"punto_venta": "cero"})
        self.assertEqual(self.configurar()["punto_venta"], 4)  # guardar datos no lo borra

    def test_encuentra_tu_certificado_en_descargas(self):
        self.configurar()
        self.s.pedido({})
        self.assertEqual(self.s.buscar_certificado()["hallados"], [])
        clave = self.dir / "certs/privada.key"
        (self.s.descargas / "ajeno.crt").write_text(util.certificado(self.dir / "otra.key"))
        (self.s.descargas / "nota.txt").write_text("hola")
        pem = util.certificado(clave)
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        der = x509.load_pem_x509_certificate(pem.encode()).public_bytes(serialization.Encoding.DER)
        (self.s.descargas / "facturae_abc.crt").write_bytes(der)  # también si viene en binario
        hallados = self.s.buscar_certificado()["hallados"]
        self.assertEqual([(h["nombre"], h["entorno"], h["nuevo"]) for h in hallados], [("facturae_abc.crt", "prod", True)])
        with self.assertRaises(fe.Freno):  # solo uno de los encontrados
            self.s.usar_certificado({"archivo": str(self.s.descargas / "ajeno.crt")})
        self.assertTrue(self.s.usar_certificado({"archivo": hallados[0]["archivo"]})["archivos"]["cert_prod"])
        self.assertFalse(self.s.buscar_certificado()["hallados"][0]["nuevo"])

    def test_entorno_segun_quien_firmo(self):
        self.assertEqual(firmas.entorno_de(util.certificado(self.dir / "k.key")), "prod")


if __name__ == "__main__":
    unittest.main()
