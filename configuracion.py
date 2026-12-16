"""Alta desde la app: datos del emisor, clave, pedido de certificado y certificados."""
from __future__ import annotations

import json
from pathlib import Path

import firmas
from emitir_factura_e import Freno, ruta

PREDETERMINADO = {
    "entorno": "homo",
    "arca": {"clave": "certs/privada.key", "cert_homo": "certs/cert_homo.crt",
             "cert_prod": "certs/cert_prod.crt", "punto_venta": 0},
    "emisor": {"cuit": 0, "razon_social": "", "domicilio": "", "ingresos_brutos": "",
               "inicio_actividades": "", "condicion_iva": "Responsable Monotributo"},
    "factura": {"descripcion": "Servicios Profesionales", "forma_pago": "Instantanea - Moneda Extranjera",
                "incoterms": "", "cancela_en_moneda_extranjera": ""},
    "archivos": {"carpeta": "~/Facturas"},
}


def numero_punto(texto) -> int:
    pv = str(texto).strip()
    if not pv.isdigit() or not 1 <= int(pv) <= 99998:
        raise Freno("El punto de venta es un número entre 1 y 99998.")
    return int(pv)


def escribir(base: Path, cfg: dict) -> None:
    base.mkdir(parents=True, exist_ok=True)
    (base / "config.toml").write_text(a_toml(cfg), encoding="utf-8")


def guardar_punto(base: Path, cfg: dict, pv) -> dict:
    cfg = json.loads(json.dumps(cfg))
    cfg["arca"]["punto_venta"] = numero_punto(pv)
    escribir(base, cfg)
    return cfg


def cuit_valido(cuit: str) -> bool:
    if len(cuit) != 11 or not cuit.isdigit():
        return False
    resto = 11 - sum(int(d) * p for d, p in zip(cuit, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return int(cuit[10]) == (0 if resto == 11 else resto)


def a_toml(cfg: dict) -> str:
    # Los textos y números de JSON son TOML válido.
    valor = lambda v: json.dumps(v, ensure_ascii=False)
    lineas = [f"{k} = {valor(v)}" for k, v in cfg.items() if not isinstance(v, dict)]
    for seccion, datos in cfg.items():
        if isinstance(datos, dict):
            lineas += ["", f"[{seccion}]"] + [f"{k} = {valor(v)}" for k, v in datos.items()]
    return "\n".join(lineas) + "\n"


def guardar(base: Path, actual: dict | None, datos: dict) -> dict:
    cfg = json.loads(json.dumps(actual or PREDETERMINADO))
    texto = lambda k: str(datos.get(k, "")).strip()
    cuit = texto("cuit").replace("-", "").replace(" ", "")
    if not cuit_valido(cuit):
        raise Freno("El CUIT no es válido: revisá los 11 dígitos.")
    for k in ("razon_social", "domicilio", "ingresos_brutos", "inicio_actividades", "condicion_iva", "carpeta"):
        if not texto(k):
            raise Freno("Completá todos los datos.")
    pv = texto("punto_venta")  # opcional acá: se puede elegir después de la lista de ARCA
    if pv:
        cfg["arca"]["punto_venta"] = numero_punto(pv)
    cfg["entorno"] = "prod" if texto("entorno") == "prod" else "homo"
    cfg["emisor"] = {"cuit": int(cuit)} | {k: texto(k) for k in (
        "razon_social", "domicilio", "ingresos_brutos", "inicio_actividades", "condicion_iva")}
    cfg["archivos"]["carpeta"] = texto("carpeta")
    escribir(base, cfg)
    return cfg


def pedido(cfg: dict) -> str:
    """Crea la clave (solo si no existe) y el pedido de certificado."""
    clave = ruta(cfg["arca"]["clave"])
    clave.parent.mkdir(parents=True, exist_ok=True)
    if not clave.exists():
        firmas.crear_clave(clave)
    return firmas.pedido_certificado(clave, cfg["emisor"]["razon_social"], cfg["emisor"]["cuit"])


def guardar_certificado(cfg: dict, entorno: str, pem: str) -> None:
    if entorno not in ("homo", "prod"):
        raise Freno("Entorno inválido.")
    clave = ruta(cfg["arca"]["clave"])
    if not clave.exists():
        raise Freno("Primero generá el pedido de certificado.")
    try:
        pem = firmas.a_pem(pem.encode())
        coincide = firmas.corresponde(pem, clave)
    except ValueError:
        raise Freno("Eso no es un certificado. Copialo entero, con las líneas BEGIN y END.")
    if not coincide:
        raise Freno("Ese certificado no corresponde a tu clave: se pidió con otra.")
    destino = ruta(cfg["arca"][f"cert_{entorno}"])
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(pem.strip() + "\n", encoding="utf-8")


def buscar_certificados(cfg: dict, carpeta: Path) -> list[dict]:
    """Certificados descargados en esa carpeta que corresponden a tu clave, el más nuevo primero."""
    clave = ruta(cfg["arca"]["clave"])
    if not clave.exists() or not carpeta.is_dir():
        return []
    hallados = []
    for archivo in carpeta.iterdir():
        if archivo.suffix.lower() not in (".crt", ".cer", ".pem") or not archivo.is_file() \
                or archivo.stat().st_size > 20_000:
            continue
        try:
            pem = firmas.a_pem(archivo.read_bytes())
            if firmas.corresponde(pem, clave):
                hallados.append({"archivo": str(archivo), "nombre": archivo.name, "pem": pem,
                                 "entorno": firmas.entorno_de(pem), "fecha": archivo.stat().st_mtime})
        except (ValueError, OSError):
            continue
    return sorted(hallados, key=lambda h: -h["fecha"])


def estado_archivos(cfg: dict) -> dict:
    return {k: ruta(cfg["arca"][k]).exists() for k in ("clave", "cert_homo", "cert_prod")}
