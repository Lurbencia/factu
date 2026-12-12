"""La app web contra el ARCA simulado."""
import os
import json, shutil, threading, unittest
from pathlib import Path

import requests

import test_factura as t
import app_web


class Web(t.Base):
    def setUp(self):
        super().setUp()
        shutil.copy(t.AQUI.parent / "config.example.toml", self.dir / "config.toml")
        self.s = app_web.Servicio(self.dir, lambda cfg: self.app(cfg["entorno"]))
        self.datos = {"entorno": "prod", "monto": "1000", "fecha": "2026-12-12",
                      "cliente": self.s.clientes()[0], "factura": self.s.cfg["factura"]}

    def test_un_resumen_se_emite_una_sola_vez(self):
        r = self.s.preparar(self.datos)
        self.assertEqual(self.falso.pedidos, [])
        self.s.emitir({"id": r["id"]})
        with self.assertRaises(t.m.Freno):
            self.s.emitir({"id": r["id"]})
        self.assertEqual(len(self.falso.pedidos), 1)

    def test_segunda_del_mes_pide_la_casilla(self):
        self.s.emitir({"id": self.s.preparar(self.datos)["id"]})
        r = self.s.preparar(self.datos)
        self.assertTrue(r["previas"])
        with self.assertRaises(t.m.Freno):
            self.s.emitir({"id": r["id"]})
        self.s.emitir({"id": r["id"], "repetida": True})
        self.assertEqual(len(self.falso.pedidos), 2)

    def test_cliente_nuevo_llega_a_arca(self):
        otro = {"nombre": "Acme <GmbH> & Co", "domicilio": "Calle 1, Berlín", "pais": "438",
                "pais_nombre": "ALEMANIA", "cuit_pais": "55000004382", "tipo": "Persona Jurídica"}
        self.assertEqual(len(self.s.guardar_cliente(otro)), 2)
        self.s.emitir({"id": self.s.preparar(self.datos | {"cliente": otro})["id"]})
        self.assertIn(b"Acme &lt;GmbH&gt; &amp; Co", self.falso.pedidos[0])
        self.assertEqual(len(self.s.borrar_cliente(otro)), 1)

    def test_datos_malos(self):
        for cambio in ({"monto": "abc"}, {"monto": "NaN"}, {"monto": "-1"}, {"cliente": {}}):
            with self.assertRaises(t.m.Freno):
                self.s.preparar(self.datos | cambio)

    def test_sin_token_o_con_otro_host_no_entra(self):
        srv = app_web.crear_servidor(self.s, "secreto")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        u = f"http://127.0.0.1:{srv.server_port}"
        self.assertEqual(requests.get(u + "/api/estado").status_code, 403)
        self.assertEqual(requests.post(u + "/api/emitir", json={}).status_code, 403)
        self.assertEqual(requests.get(u + "/api/estado", headers={"X-Token": "secreto", "Host": "malo.com"}).status_code, 403)
        self.assertEqual(requests.get(u + "/api/estado", headers={"X-Token": "secreto"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()


class Alta(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        t.m.BASE, anterior = self.dir, t.m.BASE
        self.addCleanup(setattr, t.m, "BASE", anterior)
        self.s = app_web.Servicio(self.dir)
        self.datos = {"cuit": "20-00000000-1", "razon_social": 'Ana "Nita" / Pérez', "domicilio": "Calle 1",
                      "ingresos_brutos": "1", "inicio_actividades": "01/01/2024", "condicion_iva": "Responsable Monotributo",
                      "punto_venta": "3", "carpeta": str(self.dir / "pdf"), "entorno": "homo"}

    def test_alta_completa_sin_red(self):
        self.assertFalse(self.s.ajustes()["configurado"])
        with self.assertRaises(t.m.Freno):
            self.s.estado("homo")
        self.assertTrue(self.s.guardar_ajustes(self.datos)["configurado"])
        self.assertEqual(app_web.Servicio(self.dir).cfg["emisor"]["razon_social"], 'Ana "Nita" / Pérez')
        self.s.descargas = self.dir
        r = self.s.pedido({})
        self.assertIn("BEGIN CERTIFICATE REQUEST", r["csr"])
        self.assertEqual(Path(r["archivo"]).read_text(encoding="utf-8"), r["csr"])
        clave = self.dir / "certs/privada.key"
        original = clave.read_bytes()
        self.s.pedido({})
        self.assertEqual(clave.read_bytes(), original)  # nunca se pisa
        if os.name != "nt":  # en Windows protege la carpeta del usuario
            self.assertEqual(clave.stat().st_mode & 0o077, 0)
        crt = t.util.certificado(clave)
        self.assertTrue(self.s.certificado({"entorno": "homo", "pem": crt})["archivos"]["cert_homo"])
        ajeno = t.util.certificado(self.dir / "otra.key")
        for malo in (ajeno, "hola"):
            with self.assertRaises(t.m.Freno):
                self.s.certificado({"entorno": "prod", "pem": malo})

    def test_cuit_mal_escrito(self):
        with self.assertRaises(t.m.Freno):
            self.s.guardar_ajustes(self.datos | {"cuit": "20000000002"})
