"""Pruebas sin red: un ARCA simulado. Correr con: python -m unittest discover tests"""
import base64, json, shutil, subprocess, sys, tempfile, tomllib, unittest, xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

import requests

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))
sys.path.insert(0, str(AQUI))
import arca, pdf, util
import emitir_factura_e as m

try:
    from lxml import etree
except ImportError:
    etree = None


class Resp:
    def __init__(self, xml, status=200):
        self.content, self.status_code = xml.encode(), status


def sobre(metodo, contenido):
    return (f'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            f'<{metodo}Response xmlns="{arca.NS}"><{metodo}Result>{contenido}</{metodo}Result>'
            f'</{metodo}Response></soap:Body></soap:Envelope>')


class ArcaFalso:
    """Guarda lo autorizado, como el real. `corte` simula un timeout al pedir el CAE."""
    def __init__(self):
        self.cmps, self.pedidos, self.llamadas, self.corte, self.rechazar = {}, [], [], None, False

    def post(self, url, data, headers, timeout):
        cuerpo = arca._sin_ns(ET.fromstring(data)).find("Body")[0]
        metodo = cuerpo.tag
        self.llamadas.append(metodo)
        err = "<FEXErr><ErrCode>0</ErrCode><ErrMsg>OK</ErrMsg></FEXErr>"
        if metodo == "loginCms":
            ta = ("<loginTicketResponse><header><expirationTime>2099-01-01T00:00:00-03:00</expirationTime>"
                  "</header><credentials><token>T</token><sign>S</sign></credentials></loginTicketResponse>")
            return Resp('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><loginCmsResponse>'
                        f'<loginCmsReturn>{ta.replace("<", "&lt;")}</loginCmsReturn></loginCmsResponse></s:Body></s:Envelope>')
        if metodo == "FEXGetLast_CMP":
            return Resp(sobre(metodo, f"<FEXResult_LastCMP><Cbte_nro>{max(self.cmps, default=0)}</Cbte_nro></FEXResult_LastCMP>{err}"))
        if metodo == "FEXGetLast_ID":
            ultimo = max((int(c["Id"]) for c in self.cmps.values()), default=10)
            return Resp(sobre(metodo, f"<FEXResultGet><Id>{ultimo}</Id></FEXResultGet>{err}"))
        if metodo == "FEXGetPARAM_Ctz":
            return Resp(sobre(metodo, f"<FEXResultGet><Mon_ctz>1500</Mon_ctz><Mon_fecha>20261211</Mon_fecha></FEXResultGet>{err}"))
        if metodo == "FEXGetCMP":
            c = self.cmps[int(cuerpo.findtext("Cmp/Cbte_nro"))]
            campos = "".join(f"<{k}>{v}</{k}>" for k, v in c.items())
            return Resp(sobre(metodo, f"<FEXResultGet>{campos}</FEXResultGet>{err}"))
        if metodo == "FEXAuthorize":
            self.pedidos.append(data)
            if self.corte == "antes":
                raise requests.Timeout("corte")
            cmp = cuerpo.find("Cmp")
            if self.rechazar:
                return Resp(sobre(metodo, f"<FEXResultAuth><Resultado>R</Resultado><Motivos_Obs>no</Motivos_Obs></FEXResultAuth>{err}"))
            self.cmps[int(cmp.findtext("Cbte_nro"))] = {
                "Id": cmp.findtext("Id"), "Fecha_cbte": cmp.findtext("Fecha_cbte"),
                "Cae": "86500000000000", "Fch_venc_Cae": cmp.findtext("Fecha_cbte")}
            if self.corte == "despues":
                raise requests.Timeout("corte")
            return Resp(sobre(metodo, "<FEXResultAuth><Cae>86500000000000</Cae><Resultado>A</Resultado>"
                                      f"<Fch_venc_Cae>{cmp.findtext('Fecha_cbte')}</Fch_venc_Cae></FEXResultAuth>{err}"))
        raise AssertionError(metodo)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.key, self.crt = self.dir / "k.key", self.dir / "c.crt"
        self.crt.write_text(util.certificado(self.key), encoding="utf-8")
        self.falso = ArcaFalso()
        m.hoy = lambda: m.date(2026, 12, 12)

    def app(self, entorno="prod", responder="s"):
        cfg = tomllib.loads((AQUI.parent / "config.example.toml").read_text(encoding="utf-8"))
        cfg["entorno"] = entorno
        cfg["archivos"]["carpeta"] = str(self.dir / "Finanzas")
        ws = arca.Wsfex(entorno, cfg["emisor"]["cuit"], self.crt, self.key, self.dir / "estado", self.falso)
        return m.App(cfg, self.dir, ws, lambda _: responder)

    def emitir(self, app, **kw):
        return app.emitir(Decimal(kw.pop("monto", "1000")), kw.pop("fecha", "2026-12-12"), **kw)


class Pruebas(Base):
    def test_verificar_sin_cliente_en_la_configuracion(self):
        app = self.app()
        del app.cfg["cliente"]  # así queda una instalación nueva desde la app
        app.ws.dummy = lambda: {"AppServer": "OK"}
        app.ws.lista = lambda metodo: [{"Pve_Nro": str(app.pv), "Pve_Bloqueado": "N"}]
        self.assertTrue(app.verificar())

    @unittest.skipUnless(shutil.which("openssl"), "sin openssl para verificar")
    def test_la_firma_lleva_el_texto_y_openssl_la_acepta(self):
        (self.dir / "f.der").write_bytes(base64.b64decode(arca.firmar_cms("<tra>ñ</tra>", self.crt, self.key)))
        r = subprocess.run(["openssl", "smime", "-verify", "-inform", "DER", "-noverify", "-binary",
                            "-in", self.dir / "f.der"], capture_output=True, check=True)
        self.assertEqual(r.stdout.decode(), "<tra>ñ</tra>")

    def test_emite_guarda_cae_y_pdf_en_la_carpeta_del_mes(self):
        destino = self.emitir(self.app())
        self.assertEqual(destino.parent.name, "Facturas 2026")
        self.assertEqual(destino.name, f"Factura 12{m.SEP}2026.pdf")
        self.assertTrue(destino.read_bytes().startswith(b"%PDF"))
        self.assertEqual(json.loads((self.dir / "emitidas.json").read_text(encoding="utf-8"))[0]["cae"], "86500000000000")
        self.assertFalse((self.dir / "estado/pendiente-prod.json").exists())

    @unittest.skipUnless(etree, "falta lxml")
    def test_pedido_cumple_el_esquema_oficial(self):
        self.emitir(self.app())
        wsdl = etree.parse(str(AQUI / "wsfexv1.wsdl"))
        nodo = wsdl.find(".//{http://www.w3.org/2001/XMLSchema}schema")
        esquema = etree.XMLSchema(etree.fromstring(etree.tostring(nodo)))
        pedido = etree.fromstring(self.falso.pedidos[0])[0][0]
        esquema.assertValid(etree.fromstring(etree.tostring(pedido)))

    def test_no_dos_en_el_mes(self):
        self.emitir(self.app())
        with self.assertRaises(m.Freno):
            self.emitir(self.app())
        self.assertEqual(len(self.falso.pedidos), 1)

    def test_detecta_la_hecha_a_mano(self):
        carpeta = self.dir / "Finanzas/Facturas 2026"
        carpeta.mkdir(parents=True)
        (carpeta / f"Factura 12{m.SEP}2026.pdf").write_bytes(b"%PDF a mano")
        with self.assertRaises(m.Freno):
            self.emitir(self.app(), si=True)
        self.assertEqual(self.falso.pedidos, [])
        segunda = self.emitir(self.app(), forzar=True)
        self.assertNotEqual(segunda.name, f"Factura 12{m.SEP}2026.pdf")
        self.assertEqual((carpeta / f"Factura 12{m.SEP}2026.pdf").read_bytes(), b"%PDF a mano")

    def test_cada_anio_tiene_su_carpeta(self):
        m.hoy = lambda: m.date(2027, 1, 10)
        destino = self.emitir(self.app(), fecha="2027-01-10")
        self.assertEqual(destino.parts[-2:], ("Facturas 2027", f"Factura 01{m.SEP}2027.pdf"))

    def test_force_con_yes_no(self):
        with self.assertRaises(m.Freno):
            self.emitir(self.app(), si=True, forzar=True)

    def test_sin_s_no_emite(self):
        self.assertIsNone(self.emitir(self.app(responder="")))
        self.assertEqual(self.falso.pedidos, [])

    def test_homo_no_bloquea_produccion_ni_ensucia_finanzas(self):
        p = self.emitir(self.app("homo"), monto="1")
        self.assertEqual(p.parent.name, "pruebas")
        self.assertFalse((self.dir / "emitidas.json").exists())
        self.assertFalse((self.dir / "Finanzas").exists())

    def test_corte_despues_de_autorizar_se_recupera_sin_duplicar(self):
        self.falso.corte = "despues"
        with self.assertRaises(requests.Timeout):
            self.emitir(self.app())
        self.falso.corte = None
        self.assertIsNone(self.emitir(self.app()))
        self.assertEqual(len(self.falso.pedidos), 1)
        self.assertEqual(len(json.loads((self.dir / "emitidas.json").read_text(encoding="utf-8"))), 1)

    def test_corte_antes_de_autorizar_permite_reintentar(self):
        self.falso.corte = "antes"
        with self.assertRaises(requests.Timeout):
            self.emitir(self.app())
        self.falso.corte = None
        self.assertIsNotNone(self.emitir(self.app()))
        self.assertEqual(len(self.falso.cmps), 1)

    def test_rechazo(self):
        self.falso.rechazar = True
        with self.assertRaises(m.Freno):
            self.emitir(self.app())
        self.assertFalse((self.dir / "emitidas.json").exists())

    def test_qr_igual_formato_que_arca(self):
        f = {"fecha": "2026-12-12", "emisor": {"cuit": 20000000001}, "punto_venta": 2, "numero": 4,
             "monto": "1000.00", "cotizacion": "1500", "cliente": {"cuit_pais": 55000000000}, "cae": "86000000000000"}
        datos = json.loads(base64.b64decode(pdf.url_qr(f).split("?p=")[1]))
        self.assertEqual(datos, {"ver": 1, "fecha": "2026-12-12", "cuit": 20000000001, "ptoVta": 2, "tipoCmp": 19,
                                 "nroCmp": 4, "importe": 1000, "moneda": "DOL", "ctz": 1500, "tipoDocRec": 80,
                                 "nroDocRec": 55000000000, "tipoCodAut": "E", "codAut": 86000000000000})


if __name__ == "__main__":
    unittest.main()
