"""Cliente mínimo de ARCA: autenticación (WSAA) y factura de exportación (WSFEXv1)."""
from __future__ import annotations

import base64
import json
import os
import ssl
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import requests
from requests.adapters import HTTPAdapter

import firmas

NS = "http://ar.gov.afip.dif.fexv1/"
URLS = {
    "homo": {
        "wsaa": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
        "wsfex": "https://wswhomo.afip.gov.ar/wsfexv1/service.asmx",
    },
    "prod": {
        "wsaa": "https://wsaa.afip.gov.ar/ws/services/LoginCms",
        "wsfex": "https://servicios1.afip.gov.ar/wsfexv1/service.asmx",
    },
}


class ArcaError(Exception):
    pass


class _TlsArca(HTTPAdapter):
    """Algunos servidores de ARCA usan claves DH cortas que OpenSSL 3 rechaza por defecto.
    Baja solo ese nivel; el certificado del servidor se sigue verificando."""

    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def _sesion() -> requests.Session:
    s = requests.Session()
    s.mount("https://", _TlsArca())
    return s


def to_xml(nombre: str, valor) -> str:
    """dict -> elementos en orden; list de tuplas (tag, valor) -> repetidos; None se omite."""
    if valor is None:
        return ""
    if isinstance(valor, dict):
        inner = "".join(to_xml(k, v) for k, v in valor.items())
    elif isinstance(valor, list):
        inner = "".join(to_xml(k, v) for k, v in valor)
    else:
        inner = escape(str(valor))
    return f"<{nombre}>{inner}</{nombre}>"


def _sin_ns(raiz: ET.Element) -> ET.Element:
    for el in raiz.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    return raiz


def _post(sesion, url: str, cuerpo: str, accion: str) -> ET.Element:
    sobre = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f"<soap:Body>{cuerpo}</soap:Body></soap:Envelope>"
    )
    r = sesion.post(
        url,
        data=sobre.encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{accion}"'},
        timeout=60,
    )
    try:
        raiz = _sin_ns(ET.fromstring(r.content))
    except ET.ParseError:
        raise ArcaError(f"Respuesta ilegible de ARCA (HTTP {r.status_code})")
    falla = raiz.findtext(".//Fault/faultstring")
    if falla:
        raise ArcaError(falla)
    if r.status_code != 200:
        raise ArcaError(f"ARCA respondió HTTP {r.status_code}")
    return raiz


def firmar_cms(tra: str, cert: Path, clave: Path) -> str:
    try:
        return base64.b64encode(firmas.firmar(tra, cert, clave)).decode()
    except (ValueError, TypeError, OSError) as e:
        raise ArcaError(f"No pude firmar con tu certificado y clave: {e}")


class Wsfex:
    def __init__(self, entorno: str, cuit: int, cert: Path, clave: Path, estado: Path, sesion=None):
        self.entorno, self.cuit, self.cert, self.clave = entorno, cuit, cert, clave
        self.estado = estado
        self.sesion = sesion or _sesion()
        self._auth = None

    # --- WSAA -------------------------------------------------------------
    def auth(self) -> dict:
        if self._auth:
            return self._auth
        cache = self.estado / f"ta-{self.entorno}.json"
        # WSAA no entrega un ticket nuevo mientras el anterior siga vigente: hay que guardarlo.
        if cache.exists():
            ta = json.loads(cache.read_text())
            vence = datetime.fromisoformat(ta["vence"])
            if vence - timedelta(minutes=5) > datetime.now(timezone.utc):
                self._auth = {"Token": ta["token"], "Sign": ta["sign"], "Cuit": self.cuit}
                return self._auth
        for archivo in (self.cert, self.clave):
            if not archivo.exists():
                raise ArcaError(f"No encuentro {archivo}. Mirá el README, pasos 1 a 3.")
        ahora = datetime.now(timezone.utc).replace(microsecond=0)
        tra = (
            '<?xml version="1.0" encoding="UTF-8"?><loginTicketRequest version="1.0"><header>'
            f"<uniqueId>{int(time.time())}</uniqueId>"
            f"<generationTime>{(ahora - timedelta(minutes=10)).isoformat()}</generationTime>"
            f"<expirationTime>{(ahora + timedelta(minutes=10)).isoformat()}</expirationTime>"
            "</header><service>wsfex</service></loginTicketRequest>"
        )
        cms = firmar_cms(tra, self.cert, self.clave)
        raiz = _post(
            self.sesion, URLS[self.entorno]["wsaa"],
            f'<loginCms xmlns="http://wsaa.view.sua.dvadac.desein.afip.gov"><in0>{cms}</in0></loginCms>',
            "",
        )
        texto = raiz.findtext(".//loginCmsReturn")
        if not texto:
            raise ArcaError("WSAA no devolvió el ticket de acceso")
        ta = _sin_ns(ET.fromstring(texto.encode("utf-8")))
        datos = {
            "token": ta.findtext(".//token"),
            "sign": ta.findtext(".//sign"),
            "vence": ta.findtext(".//expirationTime"),
        }
        self.estado.mkdir(parents=True, exist_ok=True)
        cache.touch(mode=0o600)
        os.chmod(cache, 0o600)
        cache.write_text(json.dumps(datos))
        self._auth = {"Token": datos["token"], "Sign": datos["sign"], "Cuit": self.cuit}
        return self._auth

    # --- WSFEXv1 ----------------------------------------------------------
    def cuerpo(self, metodo: str, parametros: dict) -> str:
        inner = "".join(to_xml(k, v) for k, v in parametros.items())
        return f'<{metodo} xmlns="{NS}">{inner}</{metodo}>'

    def llamar(self, metodo: str, parametros: dict) -> ET.Element:
        raiz = _post(self.sesion, URLS[self.entorno]["wsfex"], self.cuerpo(metodo, parametros), NS + metodo)
        res = raiz.find(f".//{metodo}Result")
        if res is None:
            raise ArcaError(f"{metodo}: respuesta sin resultado")
        codigo = res.findtext("FEXErr/ErrCode", "0")
        if codigo != "0":
            raise ArcaError(f"{metodo}: error {codigo}: {res.findtext('FEXErr/ErrMsg', '')}")
        return res

    def ultimo_id(self) -> int:
        return int(self.llamar("FEXGetLast_ID", {"Auth": self.auth()}).findtext("FEXResultGet/Id") or 0)

    def ultimo_comprobante(self, punto_venta: int, tipo: int = 19) -> int:
        a = self.auth()
        auth = {"Token": a["Token"], "Sign": a["Sign"], "Cuit": a["Cuit"],
                "Pto_venta": punto_venta, "Cbte_Tipo": tipo}
        res = self.llamar("FEXGetLast_CMP", {"Auth": auth})
        return int(res.findtext("FEXResult_LastCMP/Cbte_nro") or 0)

    def comprobante(self, punto_venta: int, numero: int, tipo: int = 19) -> dict:
        res = self.llamar("FEXGetCMP", {
            "Auth": self.auth(),
            "Cmp": {"Cbte_tipo": tipo, "Punto_vta": punto_venta, "Cbte_nro": numero},
        })
        nodo = res.find("FEXResultGet")
        if nodo is None:
            raise ArcaError("FEXGetCMP no devolvió el comprobante")
        return {h.tag: (h.text or "") for h in nodo if len(h) == 0}

    def cotizacion(self, moneda: str, fecha: str | None = None) -> tuple[str, str]:
        res = self.llamar("FEXGetPARAM_Ctz", {"Auth": self.auth(), "Mon_id": moneda, "FchCotiz": fecha})
        valor = res.findtext("FEXResultGet/Mon_ctz")
        if not valor or float(valor) <= 0:
            raise ArcaError(f"ARCA no devolvió cotización para {moneda}")
        return valor, res.findtext("FEXResultGet/Mon_fecha", "")

    def autorizar(self, cmp: dict) -> dict:
        res = self.llamar("FEXAuthorize", {"Auth": self.auth(), "Cmp": cmp})
        nodo = res.find("FEXResultAuth")
        if nodo is None:
            raise ArcaError("FEXAuthorize no devolvió resultado")
        return {h.tag: (h.text or "") for h in nodo}

    def lista(self, metodo: str) -> list[dict]:
        res = self.llamar(metodo, {"Auth": self.auth()})
        nodo = res.find("FEXResultGet")
        filas = [{h.tag: (h.text or "").strip() for h in item} for item in (nodo if nodo is not None else [])]
        return [f for f in filas if f]  # ARCA mete entradas vacías en la lista de países

    def dummy(self) -> dict:
        raiz = _post(self.sesion, URLS[self.entorno]["wsfex"], self.cuerpo("FEXDummy", {}), NS + "FEXDummy")
        res = raiz.find(".//FEXDummyResult")
        return {h.tag: h.text for h in (res if res is not None else [])}
