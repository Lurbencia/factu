#!/usr/bin/env python3
"""Emite la Factura E mensual por el web service de ARCA (WSFEXv1)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

import pdf
from arca import ArcaError, Wsfex

CODIGO = Path(__file__).resolve().parent
# La app guarda sus datos aparte, para poder moverla o actualizarla sin perderlos.
BASE = Path(os.environ.get("FACTU_DATOS") or CODIGO)
AR = timezone(timedelta(hours=-3))
# Windows no admite ":" en nombres de archivo; en Mac, Finder lo muestra como "/".
SEP = "-" if os.name == "nt" else ":"


class Freno(Exception):
    """Algo que hay que mirar antes de seguir. No se emitió nada."""


def ruta(texto: str) -> Path:
    p = Path(texto).expanduser()
    return p if p.is_absolute() else BASE / p


def hoy() -> date:
    return datetime.now(AR).date()


def iso(yyyymmdd: str) -> str:
    s = yyyymmdd.replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def leer_json(p: Path, defecto):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else defecto


def escribir_json(p: Path, datos) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


class App:
    def __init__(self, cfg: dict, base: Path = BASE, ws: Wsfex | None = None, preguntar=input):
        self.cfg, self.preguntar = cfg, preguntar
        self.entorno = cfg["entorno"]
        if self.entorno not in ("homo", "prod"):
            raise Freno('En config.toml, entorno tiene que ser "homo" o "prod".')
        self.pv = int(cfg["arca"]["punto_venta"])
        sufijo = "" if self.entorno == "prod" else "_homo"
        self.registro = base / f"emitidas{sufijo}.json"
        self.pendiente = base / "estado" / f"pendiente-{self.entorno}.json"
        self.pruebas = base / "pruebas"
        self.ws = ws or Wsfex(
            self.entorno, int(cfg["emisor"]["cuit"]), ruta(cfg["arca"][f"cert_{self.entorno}"]),
            ruta(cfg["arca"]["clave"]), base / "estado")

    # --- archivos ---------------------------------------------------------
    def carpeta_anio(self, fecha: str) -> Path:
        return ruta(self.cfg["archivos"]["carpeta"]) / f"Facturas {fecha[:4]}"

    def ruta_pdf(self, f: dict) -> Path:
        """Facturas AAAA/Factura MM:AAAA.pdf (MM-AAAA en Windows). Nunca pisa un archivo."""
        if f.get("archivo"):
            return Path(f["archivo"])
        if self.entorno != "prod":
            return self.pruebas / f"{f['emisor']['cuit']}_019_{f['punto_venta']:05d}_{f['numero']:08d}.pdf"
        carpeta = self.carpeta_anio(f["fecha"])
        base = f"Factura {f['fecha'][5:7]}{SEP}{f['fecha'][:4]}"
        destino = carpeta / f"{base}.pdf"
        if destino.exists():  # otra factura en el mismo mes
            cliente = "".join(c for c in f["cliente"]["nombre"] if c not in '<>:"/\\|?*' and c >= " ").strip()[:60]
            destino = carpeta / f"{base} - {cliente} ({f['punto_venta']:05d}-{f['numero']:08d}).pdf"
        return destino

    def guardar(self, f: dict) -> Path:
        """Primero el CAE (lo que no se puede perder), después el PDF."""
        registro = leer_json(self.registro, [])
        previo = next((r for r in registro
                       if r["punto_venta"] == f["punto_venta"] and r["numero"] == f["numero"]), None)
        destino = self.ruta_pdf(previo or f)
        f["archivo"] = str(destino)
        if not previo:
            escribir_json(self.registro, registro + [f])
        self.pendiente.unlink(missing_ok=True)
        pdf.generar(f, destino)
        return destino

    def del_mes(self, fecha: str) -> list[Path]:
        """PDF de ese mes en la carpeta, incluidos los de facturas hechas a mano."""
        carpeta, mes = self.carpeta_anio(fecha), fecha[5:7]
        nombrados = set(carpeta.glob(f"Factura {mes}{SEP}{fecha[:4]}*.pdf"))
        # Los que se guardan con el nombre que les pone ARCA no dicen el mes: vale la fecha del archivo.
        de_arca = {p for p in carpeta.glob("*_019_*.pdf")
                   if datetime.fromtimestamp(p.stat().st_mtime, AR).strftime("%Y-%m") == fecha[:7]}
        return sorted(nombrados | de_arca)

    # --- controles --------------------------------------------------------
    def ya_emitidas(self, fecha: str) -> list[str]:
        mes, hallazgos = fecha[:7], []
        for r in leer_json(self.registro, []):
            if r["fecha"][:7] == mes:
                hallazgos.append(f"{self.registro.name}: {r['punto_venta']:05d}-{r['numero']:08d} del {r['fecha']}")
        if self.entorno == "prod":
            # Incluye las hechas a mano en Comprobantes en línea, que este script no registró.
            hallazgos += [str(p) for p in self.del_mes(fecha)]
            ultimo = self.ws.ultimo_comprobante(self.pv)
            if ultimo:
                c = self.ws.comprobante(self.pv, ultimo)
                if iso(c.get("Fecha_cbte", ""))[:7] == mes:
                    hallazgos.append(f"ARCA: {self.pv:05d}-{ultimo:08d} del {iso(c['Fecha_cbte'])}")
        return hallazgos

    def recuperar(self) -> dict | None:
        """Si un envío anterior quedó sin respuesta, averigua si ARCA lo autorizó."""
        p = leer_json(self.pendiente, None)
        if not p:
            return None
        if self.ws.ultimo_comprobante(self.pv) >= p["numero"]:
            c = self.ws.comprobante(self.pv, p["numero"])
            if c.get("Id") == str(p["id"]) and c.get("Cae"):
                f = p["factura"] | {"cae": c["Cae"], "cae_vto": iso(c["Fch_venc_Cae"])}
                destino = self.guardar(f)
                print(f"El envío anterior SÍ había sido autorizado. CAE {f['cae']}\nPDF: {destino}")
                return f
        self.pendiente.unlink()
        print("El envío anterior no llegó a autorizarse. Sigo.")
        return None

    # --- emisión ----------------------------------------------------------
    def cotizacion(self, fecha: str) -> tuple[str, str]:
        d = date.fromisoformat(fecha)
        if d >= hoy():
            return self.ws.cotizacion("DOL")
        # Fecha atrasada: la del último día hábil anterior.
        ultimo_error = None
        for atras in range(1, 8):
            try:
                return self.ws.cotizacion("DOL", (d - timedelta(days=atras)).isoformat())
            except ArcaError as e:
                ultimo_error = e
        raise ultimo_error

    def armar(self, monto: Decimal, fecha: str, cliente=None, factura=None) -> tuple[dict, dict]:
        cli = cliente or self.cfg.get("cliente")
        if not cli:
            raise Freno("Falta el cliente: cargalo desde la app o en [cliente] de config.toml.")
        if not self.pv:
            raise Freno("Falta elegir el punto de venta: hacelo en Ajustes.")
        fac = self.cfg["factura"] | (factura or {})
        ctz, ctz_fecha = self.cotizacion(fecha)
        numero = self.ws.ultimo_comprobante(self.pv) + 1
        ident = self.ws.ultimo_id() + 1
        importe = f"{monto:.2f}"
        compacta = fecha.replace("-", "")
        # El orden de las claves es el que exige el WSDL.
        cmp = {
            "Id": ident, "Fecha_cbte": compacta, "Cbte_Tipo": 19, "Punto_vta": self.pv,
            "Cbte_nro": numero, "Tipo_expo": 2, "Permiso_existente": "", "Dst_cmp": cli["pais"],
            "Cliente": cli["nombre"], "Cuit_pais_cliente": cli["cuit_pais"],
            "Domicilio_cliente": cli["domicilio"], "Id_impositivo": cli["id_impositivo"],
            "Moneda_Id": "DOL", "Moneda_ctz": ctz,
            "CanMisMonExt": fac.get("cancela_en_moneda_extranjera") or None,
            "Imp_total": importe, "Forma_pago": fac["forma_pago"],
            "Incoterms": fac.get("incoterms") or None, "Idioma_cbte": 1,
            "Items": [("Item", {
                "Pro_codigo": "0001", "Pro_ds": fac["descripcion"], "Pro_qty": 1, "Pro_umed": 7,
                "Pro_precio_uni": importe, "Pro_bonificacion": 0, "Pro_total_item": importe,
            })],
            "Fecha_pago": compacta,
        }
        f = {
            "entorno": self.entorno, "punto_venta": self.pv, "numero": numero, "fecha": fecha,
            "fecha_pago": fecha, "monto": importe, "cotizacion": ctz, "cotizacion_fecha": ctz_fecha,
            "descripcion": fac["descripcion"], "forma_pago": fac["forma_pago"],
            "incoterms": fac.get("incoterms", ""), "emisor": self.cfg["emisor"], "cliente": cli,
        }
        return cmp, f

    def validar(self, monto: Decimal, fecha: str) -> None:
        if monto <= 0 or monto != monto.quantize(Decimal("0.01")):
            raise Freno("El monto tiene que ser mayor a 0 y con dos decimales como máximo.")
        d = date.fromisoformat(fecha)
        if abs((d - hoy()).days) > 5 or (d.year, d.month) > (hoy().year, hoy().month):
            raise Freno("ARCA solo acepta fechas hasta 5 días de distancia y no posteriores al mes en curso.")

    def confirmar(self, cmp: dict, f: dict) -> tuple[Path, str]:
        """Pide el CAE. Es el único lugar que emite."""
        escribir_json(self.pendiente, {"id": cmp["Id"], "numero": f["numero"], "factura": f})
        r = self.ws.autorizar(cmp)
        if r.get("Resultado") != "A" or not r.get("Cae"):
            self.pendiente.unlink(missing_ok=True)
            raise Freno(f"ARCA rechazó el comprobante: {r.get('Motivos_Obs') or r}")
        f |= {"cae": r["Cae"], "cae_vto": iso(r["Fch_venc_Cae"])}
        return self.guardar(f), r.get("Motivos_Obs", "")

    def emitir(self, monto: Decimal, fecha: str, si: bool = False, forzar: bool = False) -> Path | None:
        if si and forzar:
            raise Freno("--force no se puede combinar con --yes: una segunda factura del mes se confirma a mano.")
        self.validar(monto, fecha)
        if self.recuperar():
            return None
        previas = self.ya_emitidas(fecha)
        if previas and self.entorno == "prod" and not forzar:
            raise Freno("Ya hay factura de ese mes:\n  " + "\n  ".join(previas) +
                        "\nSi de verdad querés otra, usá --force.")
        cmp, f = self.armar(monto, fecha)
        pesos = (monto * Decimal(f["cotizacion"])).quantize(Decimal("0.01"))
        print(f"""
  Entorno       {'PRODUCCIÓN (factura real)' if self.entorno == 'prod' else 'homologación (prueba)'}
  Comprobante   E {self.pv:05d}-{f['numero']:08d}
  Fecha         {f['fecha']}
  Cliente       {f['cliente']['nombre']}
  Concepto      {f['descripcion']}
  Importe       USD {f['monto']}
  Cotización    {f['cotizacion']} (del {f['cotizacion_fecha']})
  En pesos      {pesos}
""")
        if previas:
            print("Ojo, ya hay de este mes:\n  " + "\n  ".join(previas))
        if not si and self.preguntar("¿Emito? [s/N] ").strip().lower() != "s":
            print("Cancelado. No se emitió nada.")
            return None
        destino, obs = self.confirmar(cmp, f)
        if obs:
            print(f"Observaciones de ARCA: {obs}")
        print(f"Autorizada. CAE {f['cae']}\nPDF: {destino}")
        return destino

    def rehacer_pdf(self, numero: int) -> Path:
        for f in leer_json(self.registro, []):
            if f["numero"] == numero and f["punto_venta"] == self.pv:
                destino = self.ruta_pdf(f)
                pdf.generar(f, destino)
                return destino
        raise Freno(f"No tengo registrada la {self.pv:05d}-{numero:08d}.")

    def verificar(self) -> bool:
        """Solo consultas: no emite nada."""
        ok = True

        def chequeo(nombre, bien, detalle=""):
            nonlocal ok
            ok = ok and bien
            print(f"  {'OK ' if bien else 'MAL'}  {nombre} {detalle}")

        print(f"Verificando en {self.entorno}…")
        estado = self.ws.dummy()
        chequeo("Servicio de ARCA", bool(estado) and set(estado.values()) == {"OK"}, str(estado))
        self.ws.auth()
        chequeo("Certificado y autorización a wsfex", True)
        puntos = self.ws.lista("FEXGetPARAM_PtoVenta")
        if self.entorno == "homo" and not puntos:
            print(f"  --   Punto de venta {self.pv}: homologación no lista ninguno, se revisa en producción")
        else:
            chequeo(f"Punto de venta {self.pv}",
                    any(p.get("Pve_Nro") == str(self.pv) and p.get("Pve_Bloqueado", "N") != "S" for p in puntos),
                    f"(ARCA informa: {[p.get('Pve_Nro') for p in puntos]})")
        cli = self.cfg.get("cliente")
        if cli:  # desde la app no hay cliente en config.toml: se elige al facturar
            paises = {p.get("DST_Codigo"): p.get("DST_Ds") for p in self.ws.lista("FEXGetPARAM_DST_pais")}
            chequeo("País de destino", str(cli["pais"]) in paises, f"{cli['pais']} = {paises.get(str(cli['pais']))}")
            cuits = {p.get("DST_CUIT"): p.get("DST_Ds") for p in self.ws.lista("FEXGetPARAM_DST_CUIT")}
            chequeo("CUIT país", str(cli["cuit_pais"]) in cuits, f"{cuits.get(str(cli['cuit_pais']))}")
        ctz, fch = self.ws.cotizacion("DOL")
        chequeo("Cotización", True, f"{ctz} (del {fch})")
        chequeo("Último comprobante", True, f"{self.ws.ultimo_comprobante(self.pv)}")
        return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--monto", help="importe en USD")
    ap.add_argument("--fecha", help="AAAA-MM-DD (por defecto, hoy)")
    ap.add_argument("--yes", action="store_true", help="emitir sin preguntar")
    ap.add_argument("--force", action="store_true", help="permitir otra factura en el mismo mes")
    ap.add_argument("--verificar", action="store_true", help="revisar la configuración sin emitir")
    ap.add_argument("--pdf", type=int, metavar="NRO", help="volver a generar el PDF de una ya emitida")
    a = ap.parse_args(argv)
    if not (BASE / "config.toml").exists():
        print("Falta config.toml: configurá desde la app o copiá config.example.toml.", file=sys.stderr)
        return 1
    try:
        app = App(tomllib.loads((BASE / "config.toml").read_text(encoding="utf-8")))
        if a.verificar:
            return 0 if app.verificar() else 1
        if a.pdf is not None:
            print(app.rehacer_pdf(a.pdf))
            return 0
        if not a.monto:
            ap.error("falta --monto")
        app.emitir(Decimal(a.monto), a.fecha or hoy().isoformat(), si=a.yes, forzar=a.force)
        return 0
    except (Freno, ArcaError) as e:
        print(f"\n{e}", file=sys.stderr)
    except requests.RequestException as e:
        print(f"\nNo pude hablar con ARCA: {e}\n"
              "Si ya habías confirmado, volvé a correr el mismo comando: primero averigua si salió.",
              file=sys.stderr)
    except (InvalidOperation, ValueError) as e:
        print(f"\nDato inválido: {e}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nInterrumpido.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
