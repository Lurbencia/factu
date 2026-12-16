"""Lee los datos del emisor de una factura hecha en ARCA (Comprobantes en línea), para autocompletar Ajustes.

El PDF se lee en esta computadora y no se guarda ni se manda a ningún lado.
"""
from __future__ import annotations

import io
import re

from pypdf import PdfReader

# Etiqueta de ARCA -> campo de Factu
ETIQUETAS = {
    "Razón Social:": "razon_social",
    "Domicilio Comercial:": "domicilio",
    "Condición frente al IVA:": "condicion_iva",
    "CUIT:": "cuit",
    "Ingresos Brutos:": "ingresos_brutos",
    "Fecha de Inicio de Actividades:": "inicio_actividades",
}
MISMA_LINEA = 2.5  # puntos: ARCA dibuja etiqueta y valor con alturas apenas distintas
ALTO_RENGLON = 13


def _textos(pdf: bytes) -> list[dict]:
    """Cada texto de la primera página, con su posición y el orden en que se dibujó."""
    try:
        pagina = PdfReader(io.BytesIO(pdf)).pages[0]
    except Exception:
        raise ValueError("No pude abrir ese archivo como PDF.")
    textos = []

    def visitar(texto, cm, tm, *_):
        texto = " ".join(texto.split())
        if texto:
            textos.append({"t": texto, "x": cm[0] * tm[4] + cm[4], "y": cm[3] * tm[5] + cm[5], "n": len(textos)})

    pagina.extract_text(visitor_text=visitar)
    return textos


def _es_etiqueta(texto: str) -> bool:
    return texto.endswith(":") or any(texto.startswith(e) for e in ETIQUETAS)


def _valor(textos: list[dict], etiqueta: dict, nombre: str, varias_lineas: bool) -> str:
    resto = etiqueta["t"][len(nombre):].strip()
    if resto:  # «Condición frente al IVA: Responsable Monotributo» viene junto
        return resto
    # Hasta dónde llega su columna: la próxima etiqueta a la derecha en el mismo renglón.
    tope = min((t["x"] for t in textos if t is not etiqueta and _es_etiqueta(t["t"])
                and abs(t["y"] - etiqueta["y"]) <= MISMA_LINEA and t["x"] > etiqueta["x"]), default=1e9)
    en_columna = lambda t: etiqueta["x"] <= t["x"] < tope and t is not etiqueta and not _es_etiqueta(t["t"])
    renglon = [t for t in textos if en_columna(t) and abs(t["y"] - etiqueta["y"]) <= MISMA_LINEA]
    if not renglon:
        return ""
    # Primero lo que se dibujó justo después de la etiqueta; si no, lo más cercano a su derecha.
    siguientes = [t for t in renglon if t["n"] > etiqueta["n"]]
    valor = min(siguientes, key=lambda t: t["n"]) if siguientes else min(renglon, key=lambda t: t["x"])
    partes = [valor["t"]]
    if varias_lineas:  # el domicilio a veces sigue en el renglón de abajo
        abajo = sorted((t for t in textos if en_columna(t)
                        and MISMA_LINEA < etiqueta["y"] - t["y"] <= ALTO_RENGLON), key=lambda t: -t["y"])
        partes += [t["t"] for t in abajo]
    return " ".join(partes).strip()


def leer(pdf: bytes) -> dict:
    """Devuelve los campos que encontró. Si es de otro formato, devuelve lo que pudo (o nada)."""
    textos = _textos(pdf)
    datos = {}
    for nombre, campo in ETIQUETAS.items():
        # Los del emisor están arriba de todo; más abajo pueden repetirse para el cliente.
        candidatos = sorted((t for t in textos if t["t"].startswith(nombre)), key=lambda t: -t["y"])
        if candidatos:
            valor = _valor(textos, candidatos[0], nombre, campo == "domicilio")
            if valor:
                datos[campo] = valor
    if "cuit" in datos:
        cuit = re.sub(r"\D", "", datos["cuit"])
        if len(cuit) == 11:
            datos["cuit"] = cuit
        else:
            del datos["cuit"]
    if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", datos.get("inicio_actividades", "")):
        datos.pop("inicio_actividades", None)
    numero = next((t for t in textos if t["t"].startswith(("Compr. Nro:", "Punto de Venta:"))), None)
    if numero:
        pv = re.search(r"(\d{4,5})(?:-\d{8})?", _valor(textos, numero, numero["t"].split(":")[0] + ":", False))
        if pv:
            datos["punto_venta_usado"] = int(pv.group(1))
    return datos
