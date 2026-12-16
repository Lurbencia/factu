#!/usr/bin/env python3
"""Interfaz en el navegador. Solo escucha en esta compu (127.0.0.1)."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import secrets
import subprocess
import sys
import threading
import tomllib
import webbrowser
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def _usar_version_actualizada() -> None:
    """Si el botón «Actualizar» dejó una versión más nueva en la carpeta de datos, arranca esa."""
    datos = os.environ.get("FACTU_DATOS")
    aqui = Path(__file__).resolve().parent
    if __name__ != "__main__" or not datos:
        return
    nueva = Path(datos) / "codigo"
    if nueva.resolve() == aqui or not (nueva / "app_web.py").exists():
        return
    version = lambda d: json.loads((d / "version.json").read_text(encoding="utf-8")).get("version", 0)
    try:
        mas_nueva = version(nueva) > version(aqui)
    except (OSError, ValueError, AttributeError):
        return
    if mas_nueva:
        import runpy
        sys.path.insert(0, str(nueva))
        runpy.run_path(str(nueva / "app_web.py"), run_name="__main__")
        sys.exit(0)


_usar_version_actualizada()

import base64

import requests

import actualizar
import configuracion
import leer_factura
import emitir_factura_e as fe
from arca import ArcaError

BASE = fe.BASE
CAMPOS_CLIENTE = ("nombre", "domicilio", "cuit_pais", "id_impositivo", "pais", "pais_nombre", "tipo")


def limpiar_cliente(c: dict) -> dict:
    d = {k: str(c.get(k, "")).strip() for k in CAMPOS_CLIENTE}
    for campo, nombre, largo in (("nombre", "Nombre", 200), ("domicilio", "Domicilio", 300)):
        if not d[campo] or len(d[campo]) > largo:
            raise fe.Freno(f"{nombre} del cliente: obligatorio y de hasta {largo} caracteres.")
    if not d["pais"].isdigit() or not d["cuit_pais"].isdigit():
        raise fe.Freno("Elegí el país y el CUIT país del cliente.")
    d["pais"], d["cuit_pais"] = int(d["pais"]), int(d["cuit_pais"])
    d["id_impositivo"] = d["id_impositivo"] or str(d["cuit_pais"])
    d["tipo"] = d["tipo"] or "Persona Jurídica"
    return d


def abrir_archivo(destino: Path) -> None:
    if os.name == "nt":
        os.startfile(destino)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(destino)], check=False)


class Servicio:
    def __init__(self, base=BASE, crear_app=None):
        self.base = base
        archivo = base / "config.toml"
        self.cfg = tomllib.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None
        self.clientes_json = base / "clientes.json"
        self.crear_app = crear_app or (lambda cfg: fe.App(cfg, base))
        self.apps, self.listas, self.borradores = {}, {}, {}
        self.descargas = Path.home() / "Downloads"
        self.lock = threading.Lock()

    def app(self, entorno: str) -> fe.App:
        if entorno not in ("homo", "prod"):
            raise fe.Freno("Entorno inválido.")
        if not self.cfg:
            raise fe.Freno("Primero completá tus datos en Ajustes.")
        if entorno not in self.apps:
            cfg = copy.deepcopy(self.cfg)
            cfg["entorno"] = entorno
            self.apps[entorno] = self.crear_app(cfg)
        return self.apps[entorno]

    def clientes(self) -> list[dict]:
        guardados = fe.leer_json(self.clientes_json, None)
        if guardados is None:
            inicial = (self.cfg or {}).get("cliente")
            guardados = [{"tipo": "Persona Jurídica"} | inicial] if inicial else []
        return guardados

    def ajustes(self, _entorno: str = "") -> dict:
        cfg = self.cfg or configuracion.PREDETERMINADO
        return {
            "configurado": bool(self.cfg), "entorno": cfg["entorno"], "carpeta": cfg["archivos"]["carpeta"],
            "punto_venta": cfg["arca"]["punto_venta"], **cfg["emisor"],
            "archivos": configuracion.estado_archivos(cfg),
        }

    def guardar_ajustes(self, datos: dict) -> dict:
        self.cfg = configuracion.guardar(self.base, self.cfg, datos)
        self.apps, self.listas, self.borradores = {}, {}, {}
        return self.ajustes()

    def pedido(self, _datos: dict) -> dict:
        if not self.cfg:
            raise fe.Freno("Primero guardá tus datos.")
        csr = configuracion.pedido(self.cfg)
        destino = self.descargas / "pedido-factu.csr"  # ARCA producción lo pide como archivo
        try:
            destino.write_text(csr, encoding="utf-8")
        except OSError:
            return {"csr": csr, "archivo": ""}
        return {"csr": csr, "archivo": str(destino)}

    def certificado(self, datos: dict) -> dict:
        if not self.cfg:
            raise fe.Freno("Primero guardá tus datos.")
        configuracion.guardar_certificado(self.cfg, datos.get("entorno"), str(datos.get("pem", "")))
        self.apps = {}
        (self.base / "estado" / f"ta-{datos['entorno']}.json").unlink(missing_ok=True)
        return self.ajustes()

    def datos_propios(self) -> Path | None:
        return Path(os.environ["FACTU_DATOS"]) if os.environ.get("FACTU_DATOS") else None

    def version(self, _entorno: str = "") -> dict:
        return actualizar.consultar(self.datos_propios())

    def actualizar(self, _datos: dict) -> dict:
        try:
            return actualizar.instalar(self.datos_propios())
        except actualizar.NoSePudo as e:
            raise fe.Freno(str(e))

    def leer_factura(self, datos: dict) -> dict:
        """Autocompleta tus datos desde una factura anterior. El PDF no se guarda."""
        try:
            pdf = base64.b64decode(str(datos.get("pdf", "")), validate=True)
            encontrados = leer_factura.leer(pdf)
        except ValueError:
            raise fe.Freno("No pude leer ese archivo. Tiene que ser el PDF de una factura hecha en ARCA.")
        if not encontrados.keys() - {"punto_venta_usado"}:
            raise fe.Freno("No encontré tus datos en ese PDF. ¿Es una factura hecha en ARCA? Si no, completalos a mano.")
        return encontrados

    def buscar_certificado(self, _entorno: str = "") -> dict:
        if not self.cfg:
            return {"hallados": []}
        hallados = configuracion.buscar_certificados(self.cfg, self.descargas)
        actuales = configuracion.estado_archivos(self.cfg)
        self.hallados = {h["archivo"]: h for h in hallados}
        return {"hallados": [{"archivo": h["archivo"], "nombre": h["nombre"], "entorno": h["entorno"],
                              "nuevo": not actuales[f"cert_{h['entorno']}"]} for h in hallados]}

    def usar_certificado(self, datos: dict) -> dict:
        h = getattr(self, "hallados", {}).get(datos.get("archivo"))
        if not h:  # solo uno de los que se acaban de encontrar, nunca cualquier archivo
            raise fe.Freno("Volvé a buscar el certificado.")
        return self.certificado({"entorno": h["entorno"], "pem": h["pem"]})

    def puntos(self, entorno: str) -> dict:
        if not self.cfg:
            raise fe.Freno("Primero guardá tus datos.")
        lista = self.app(entorno).ws.lista("FEXGetPARAM_PtoVenta")
        activos = [{"numero": int(p["Pve_Nro"])} for p in lista
                   if p.get("Pve_Nro", "").isdigit() and p.get("Pve_Bloqueado", "N") != "S" and not p.get("Pve_FchBaja")]
        return {"puntos": activos, "actual": self.cfg["arca"]["punto_venta"]}

    def elegir_punto(self, datos: dict) -> dict:
        if not self.cfg:
            raise fe.Freno("Primero guardá tus datos.")
        self.cfg = configuracion.guardar_punto(self.base, self.cfg, datos.get("punto_venta", ""))
        self.apps, self.borradores = {}, {}
        return self.ajustes()

    def verificar(self, datos: dict) -> dict:
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            bien = self.app(datos.get("entorno")).verificar()
        return {"bien": bien, "detalle": salida.getvalue()}

    def estado(self, entorno: str) -> dict:
        app = self.app(entorno)
        return {
            "entorno_por_defecto": self.cfg["entorno"], "punto_venta": app.pv,
            "hoy": fe.hoy().isoformat(), "clientes": self.clientes(),
            "factura": self.cfg["factura"],
            "historial": [
                {"numero": f["numero"], "punto_venta": f["punto_venta"], "fecha": f["fecha"],
                 "cliente": f["cliente"]["nombre"], "monto": f["monto"], "cae": f["cae"]}
                for f in reversed(fe.leer_json(app.registro, []))
            ],
        }

    def paises(self, entorno: str) -> dict:
        if entorno not in self.listas:
            ws = self.app(entorno).ws
            self.listas[entorno] = {
                "paises": sorted(({"codigo": p["DST_Codigo"], "nombre": p["DST_Ds"]}
                                  for p in ws.lista("FEXGetPARAM_DST_pais")), key=lambda p: p["nombre"]),
                "cuits": [{"cuit": p["DST_CUIT"], "nombre": p["DST_Ds"]}
                          for p in ws.lista("FEXGetPARAM_DST_CUIT")],
            }
        return self.listas[entorno]

    def guardar_cliente(self, datos: dict) -> list[dict]:
        cliente = limpiar_cliente(datos)
        lista = [c for c in self.clientes() if c["nombre"] != cliente["nombre"]] + [cliente]
        fe.escribir_json(self.clientes_json, lista)
        return lista

    def borrar_cliente(self, datos: dict) -> list[dict]:
        lista = [c for c in self.clientes() if c["nombre"] != datos.get("nombre")]
        fe.escribir_json(self.clientes_json, lista)
        return lista

    def preparar(self, datos: dict) -> dict:
        """Arma el resumen. No emite."""
        app = self.app(datos.get("entorno"))
        cliente = limpiar_cliente(datos.get("cliente", {}))
        factura = {k: str(datos.get("factura", {}).get(k, "")).strip()
                   for k in ("descripcion", "forma_pago", "incoterms")}
        if not factura["descripcion"] or not factura["forma_pago"] or len(factura["forma_pago"]) > 50:
            raise fe.Freno("Completá el concepto y la forma de pago (hasta 50 caracteres).")
        try:
            monto = Decimal(str(datos.get("monto", "")).replace(",", "."))
            if not monto.is_finite():
                raise InvalidOperation
        except InvalidOperation:
            raise fe.Freno("Escribí el importe, por ejemplo 1458 o 1458,50.")
        fecha = str(datos.get("fecha", ""))
        app.validar(monto, fecha)
        recuperada = app.recuperar()
        if recuperada:
            return {"recuperada": recuperada}
        previas = app.ya_emitidas(fecha)
        cmp, f = app.armar(monto, fecha, cliente, factura)
        ident = secrets.token_urlsafe(16)
        self.borradores = {ident: (app, cmp, f, bool(previas))}  # vale solo el último resumen
        pesos = (monto * Decimal(f["cotizacion"])).quantize(Decimal("0.01"))
        return {"id": ident, "factura": f, "pesos": str(pesos), "previas": previas}

    def emitir(self, datos: dict) -> dict:
        borrador = self.borradores.get(datos.get("id"))
        if not borrador:
            raise fe.Freno("Ese resumen ya no vale. Volvé a revisar la factura antes de emitir.")
        app, cmp, f, hay_previas = borrador
        if hay_previas and app.entorno == "prod" and datos.get("repetida") is not True:
            raise fe.Freno("Ya hay facturas de este mes. Marcá la casilla si querés emitir otra.")
        del self.borradores[datos["id"]]  # un resumen se emite una sola vez
        _, obs = app.confirmar(cmp, f)
        return {"factura": f, "observaciones": obs}

    def abrir(self, datos: dict) -> dict:
        app = self.app(datos.get("entorno"))
        for f in fe.leer_json(app.registro, []):
            if f["numero"] == datos.get("numero") and f["punto_venta"] == datos.get("punto_venta"):
                destino = app.ruta_pdf(f)
                if not destino.exists():
                    fe.pdf.generar(f, destino)
                abrir_archivo(destino)
                return {"ok": True}
        raise fe.Freno("No encuentro esa factura.")


def crear_servidor(servicio: Servicio, token: str, puerto: int = 0) -> ThreadingHTTPServer:
    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def responder(self, codigo: int, cuerpo: bytes, tipo="application/json"):
            self.send_response(codigo)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(cuerpo)

        def permitido(self) -> bool:
            # El Host evita que otra web llegue acá por DNS rebinding.
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def api(self, funcion, *args, bloquear=True):
            if not secrets.compare_digest(self.headers.get("X-Token", ""), token):
                return self.responder(403, b'{"error":"Recarga la pagina desde el lanzador."}')
            codigo = 400
            try:
                with servicio.lock if bloquear else contextlib.nullcontext():
                    salida = funcion(*args)
                codigo = 200
            except (fe.Freno, ArcaError) as e:
                salida = {"error": str(e)}
            except requests.RequestException as e:
                salida = {"error": f"No pude hablar con ARCA ({type(e).__name__}). Si estabas emitiendo, "
                                   "tocá «Revisar factura» de nuevo: primero averigua si salió."}
            except Exception as e:  # que el navegador nunca quede esperando
                salida = {"error": f"Error inesperado: {type(e).__name__}: {e}"}
            self.responder(codigo, json.dumps(salida, ensure_ascii=False, default=str).encode())

        def do_GET(self):
            url = urlsplit(self.path)
            entorno = parse_qs(url.query).get("entorno", [(servicio.cfg or configuracion.PREDETERMINADO)["entorno"]])[0]
            if not self.permitido():
                return self.responder(403, b"{}")
            if url.path == "/":
                if parse_qs(url.query).get("t", [""])[0] != token:
                    return self.responder(403, "Abrí la app con el lanzador.".encode(), "text/plain")
                pagina = (fe.CODIGO / "app.html").read_text(encoding="utf-8").replace("__TOKEN__", token)
                return self.responder(200, pagina.encode(), "text/html")
            if url.path == "/api/ajustes":
                return self.api(servicio.ajustes, entorno)
            if url.path == "/api/estado":
                return self.api(servicio.estado, entorno)
            if url.path == "/api/buscar_certificado":
                return self.api(servicio.buscar_certificado, entorno)
            if url.path == "/api/puntos":
                return self.api(servicio.puntos, entorno)
            if url.path == "/api/version":  # sin el candado: no frena la app si GitHub tarda
                return self.api(servicio.version, entorno, bloquear=False)
            if url.path == "/api/paises":
                return self.api(servicio.paises, entorno)
            self.responder(404, b"{}")

        def do_POST(self):
            rutas = {"/api/preparar": servicio.preparar, "/api/emitir": servicio.emitir,
                     "/api/clientes": servicio.guardar_cliente, "/api/clientes/borrar": servicio.borrar_cliente,
                     "/api/abrir": servicio.abrir, "/api/ajustes": servicio.guardar_ajustes,
                     "/api/pedido": servicio.pedido, "/api/certificado": servicio.certificado,
                     "/api/verificar": servicio.verificar, "/api/leer_factura": servicio.leer_factura,
                     "/api/usar_certificado": servicio.usar_certificado, "/api/punto": servicio.elegir_punto,
                     "/api/actualizar": servicio.actualizar, "/api/reiniciar": reiniciar}
            largo = int(self.headers.get("Content-Length") or 0)
            if not self.permitido() or self.path not in rutas or largo > (8_000_000 if self.path == "/api/leer_factura" else 100_000):
                return self.responder(403, b"{}")
            try:
                datos = json.loads(self.rfile.read(largo) or b"{}")
            except ValueError:
                return self.responder(400, b"{}")
            self.api(rutas[self.path], datos)

    def reiniciar(_datos: dict) -> dict:
        if not (Path(os.environ.get("FACTU_DATOS", "-")) / "codigo" / "app_web.py").exists():
            raise fe.Freno("No hay una versión nueva instalada.")

        def despues():  # cuando ya se respondió; main() hace el resto al salir de serve_forever
            import time
            time.sleep(0.3)
            servidor.reiniciar = True
            servidor.shutdown()
        threading.Thread(target=despues, daemon=True).start()
        return {"ok": True}

    Manejador.lock = servicio.lock
    servidor = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
    servidor.reiniciar = False
    return servidor


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--puerto", type=int, default=0)
    ap.add_argument("--sin-navegador", action="store_true")
    ap.add_argument("--vigilar-stdin", action="store_true", help="cerrarse cuando se cierra la app")
    a = ap.parse_args()
    # Al reiniciar después de actualizar se conservan puerto y clave: la ventana solo recarga.
    reinicio = os.environ.pop("FACTU_TOKEN", "")
    token = reinicio or secrets.token_urlsafe(24)
    puerto = a.puerto or int(os.environ.pop("FACTU_PUERTO", "0") or 0)
    servidor = crear_servidor(Servicio(), token, puerto)
    url = f"http://127.0.0.1:{servidor.server_port}/?t={token}"
    print(f"Factu abierta en {url}\nPara cerrarla, cerrá esta ventana.", flush=True)
    if not a.sin_navegador and not reinicio:
        webbrowser.open(url)
    if a.vigilar_stdin:
        def vigilar():
            sys.stdin.read()
            with servidor.RequestHandlerClass.lock:  # no cortar en medio de un pedido a ARCA
                os._exit(0)
        threading.Thread(target=vigilar, daemon=True).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    if servidor.reiniciar:
        servidor.server_close()
        servidor.RequestHandlerClass.lock.acquire()  # que termine lo que esté en curso con ARCA
        actualizar.reiniciar(servidor.server_port, token)


if __name__ == "__main__":
    main()
