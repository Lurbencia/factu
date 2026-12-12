"""PDF de la Factura E (original, duplicado y copia), con el mismo contenido que las de ARCA."""
from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

ANCHO, ALTO = A4


def url_qr(f: dict) -> str:
    datos = {
        "ver": 1, "fecha": f["fecha"], "cuit": f["emisor"]["cuit"],
        "ptoVta": f["punto_venta"], "tipoCmp": 19, "nroCmp": f["numero"],
        "importe": float(f["monto"]), "moneda": "DOL", "ctz": float(f["cotizacion"]),
        "tipoDocRec": 80, "nroDocRec": f["cliente"]["cuit_pais"],
        "tipoCodAut": "E", "codAut": int(f["cae"]),
    }
    crudo = json.dumps(datos, separators=(",", ":")).encode()
    return "https://www.arca.gob.ar/fe/qr/?p=" + base64.b64encode(crudo).decode()


def _fecha(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def _num(v, decimales=2) -> str:
    return f"{Decimal(str(v)):.{decimales}f}".replace(".", ",")


def _texto(c, x, y, etiqueta, valor="", tam=9, ancho=None):
    """Etiqueta en negrita + valor. Devuelve la y de la línea siguiente."""
    c.setFont("Helvetica-Bold", tam)
    c.drawString(x, y, etiqueta)
    x2 = x + (c.stringWidth(etiqueta, "Helvetica-Bold", tam) + 4 if etiqueta else 0)
    c.setFont("Helvetica", tam)
    lineas = simpleSplit(str(valor), "Helvetica", tam, (ancho or ANCHO) - (x2 - x)) or [""]
    for i, linea in enumerate(lineas):
        c.drawString(x2 if i == 0 else x, y - i * (tam + 2), linea)
    return y - len(lineas) * (tam + 2) - 4


def _pagina(c, f: dict, copia: str):
    e, cli = f["emisor"], f["cliente"]
    c.setLineWidth(0.7)
    c.rect(20, ALTO - 40, ANCHO - 40, 22)
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(ANCHO / 2, ALTO - 34, copia)

    c.rect(20, ALTO - 190, ANCHO - 40, 150)
    c.line(ANCHO / 2, ALTO - 190, ANCHO / 2, ALTO - 82)
    c.rect(ANCHO / 2 - 22, ALTO - 82, 44, 42)
    c.setFont("Helvetica-Bold", 24)
    c.drawCentredString(ANCHO / 2, ALTO - 68, "E")
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(ANCHO / 2, ALTO - 78, "COD. 19")

    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(150, ALTO - 66, e["razon_social"])
    y = _texto(c, 28, ALTO - 120, "Razón Social:", e["razon_social"], ancho=260)
    y = _texto(c, 28, y, "Domicilio Comercial:", e["domicilio"], ancho=260)
    _texto(c, 28, y, "Condición frente al IVA:", e["condicion_iva"], ancho=260)

    x = ANCHO / 2 + 36
    c.setFont("Helvetica-Bold", 13)
    c.drawString(x, ALTO - 62, "FACTURA DE EXPORTACIÓN")
    y = _texto(c, x, ALTO - 92, "Compr. Nro:", f"{f['punto_venta']:05d}-{f['numero']:08d}", 10)
    y = _texto(c, x, y, "Fecha de Emisión:", _fecha(f["fecha"]), 10)
    y = _texto(c, x, y - 4, "CUIT:", e["cuit"])
    y = _texto(c, x, y, "Ingresos Brutos:", e["ingresos_brutos"])
    y = _texto(c, x, y, "Fecha de Inicio de Actividades:", e["inicio_actividades"])
    _texto(c, x, y, "IVA EXENTO OPERACIÓN DE EXPORTACIÓN")

    c.rect(20, ALTO - 262, ANCHO - 40, 72)
    _texto(c, 28, ALTO - 204, "Señor(es):", cli["nombre"], ancho=220)
    _texto(c, 290, ALTO - 204, "Domicilio:", cli["domicilio"], ancho=270)
    y = _texto(c, 28, ALTO - 236, "CUIT País:", f"{cli['cuit_pais']} ({cli['pais_nombre']} - {cli.get('tipo', 'Persona Jurídica')})")
    _texto(c, 28, y, "ID Impositivo:", cli["id_impositivo"])

    c.rect(20, ALTO - 306, ANCHO - 40, 38)
    y = _texto(c, 28, ALTO - 281, "Divisa:", "USD - Dólar Estadounidense")
    _texto(c, 28, y, "Destino del Comprobante:", cli["pais_nombre"])

    c.rect(20, ALTO - 340, ANCHO - 40, 26)
    _texto(c, 28, ALTO - 330, "Forma de Pago:", f["forma_pago"], 8, ancho=260)
    _texto(c, 300, ALTO - 330, "Fecha de Pago:", _fecha(f["fecha_pago"]), 8)
    if f["incoterms"]:
        _texto(c, 450, ALTO - 330, "Incoterms:", f["incoterms"], 8)

    c.setFillGray(0.85)
    c.rect(20, ALTO - 362, ANCHO - 40, 18, fill=1)
    c.setFillGray(0)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(28, ALTO - 356, "Ítem")
    c.drawString(58, ALTO - 356, "Descripción")
    c.drawRightString(420, ALTO - 356, "Cantidad")
    c.drawRightString(498, ALTO - 356, "Precio Unit. (USD)")
    c.drawRightString(ANCHO - 26, ALTO - 356, "Total (USD)")
    c.setFont("Helvetica", 8)
    c.drawString(28, ALTO - 378, "0001")
    for i, linea in enumerate(simpleSplit(f["descripcion"], "Helvetica", 8, 280)):
        c.drawString(58, ALTO - 378 - i * 10, linea)
    c.drawRightString(420, ALTO - 378, _num(1, 6))
    c.drawRightString(420, ALTO - 390, "U. Medida: unidades")
    c.drawRightString(498, ALTO - 378, _num(f["monto"], 6))
    c.drawRightString(ANCHO - 26, ALTO - 378, _num(f["monto"]))

    c.rect(20, 120, ANCHO - 40, 52)
    _texto(c, 28, 158, "Tipo de Cambio:", f"{Decimal(str(f['cotizacion'])):.6f}", 9)
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(ANCHO - 26, 158, "Divisa: USD - Dólar Estadounidense")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(ANCHO - 26, 132, f"Importe Total: USD {_num(f['monto'])}")

    qr = QrCodeWidget(url_qr(f), barLevel="M")
    x0, y0, x1, y1 = qr.getBounds()
    lado = 82
    d = Drawing(lado, lado, transform=[lado / (x1 - x0), 0, 0, lado / (y1 - y0), 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, 24, 30)
    c.setFont("Helvetica-BoldOblique", 9)
    c.drawString(115, 56, "Comprobante Autorizado")
    _texto(c, 400, 100, "CAE N°:", f["cae"], 10)
    _texto(c, 400, 84, "Fecha de Vto. de CAE:", _fecha(f["cae_vto"]), 9)

    if f["entorno"] != "prod":
        c.saveState()
        c.translate(ANCHO / 2, ALTO / 2 - 40)
        c.rotate(35)
        c.setFillColorRGB(0.85, 0.1, 0.1, alpha=0.35)
        c.setFont("Helvetica-Bold", 34)
        c.drawCentredString(0, 0, "PRUEBA - SIN VALIDEZ FISCAL")
        c.restoreState()
    c.showPage()


def generar(f: dict, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(destino), pagesize=A4)
    c.setTitle(f"Factura E {f['punto_venta']:05d}-{f['numero']:08d}")
    for copia in ("ORIGINAL", "DUPLICADO", "COPIA"):
        _pagina(c, f, copia)
    c.save()
