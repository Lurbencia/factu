"""Actualizaciones con un botón: mira en GitHub si hay una versión nueva y la instala.

El código nuevo va a la carpeta de datos de Factu (codigo/), no adentro de la app:
así en Mac no se toca la app firmada. Al arrancar, app_web.py usa esa carpeta si es más nueva.
Para publicar una versión, subí el número de version.json.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import requests

# FACTU_FUENTE es solo para probar contra una copia local; normalmente es el repo oficial.
FUENTE = os.environ.get("FACTU_FUENTE", "")
URL_VERSION = f"{FUENTE}/version.json" if FUENTE else "https://raw.githubusercontent.com/Lurbencia/factu/main/version.json"
URL_ZIP = f"{FUENTE}/factu.zip" if FUENTE else "https://codeload.github.com/Lurbencia/factu/zip/refs/heads/main"
CODIGO = Path(__file__).resolve().parent
MAXIMO = 20_000_000


class NoSePudo(Exception):
    pass


def version_de(carpeta: Path) -> int:
    try:
        return int(json.loads((carpeta / "version.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def motivo_para_no(datos: Path | None) -> str:
    """Por qué esta instalación no se actualiza sola ("" si puede)."""
    if not datos:
        return "Estás usando Factu desde una copia del código: actualizala con git pull."
    if (CODIGO / ".git").exists():
        return "Estás usando Factu desde una copia del repo: actualizala con git pull."
    return ""


def consultar(datos: Path | None) -> dict:
    actual = version_de(CODIGO)
    r = {"actual": actual, "nueva": None, "novedades": "", "puede": not motivo_para_no(datos),
         "motivo": motivo_para_no(datos)}
    try:
        info = requests.get(URL_VERSION, timeout=5).json()
        if int(info["version"]) > actual:
            r["nueva"], r["novedades"] = int(info["version"]), str(info.get("novedades", ""))[:500]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass  # sin internet o GitHub no responde: no se avisa nada
    return r


def _archivos_del_zip(contenido: bytes) -> dict[str, bytes]:
    """Solo los archivos sueltos de la raíz del repo que hacen falta para correr."""
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile:
        raise NoSePudo("La descarga vino rota. Probá de nuevo en un rato.")
    if len({i.filename.split("/")[0] for i in z.infolist()}) != 1:  # GitHub pone todo en una sola carpeta
        raise NoSePudo("La descarga no es la de Factu.")
    archivos = {}
    for info in z.infolist():
        partes = info.filename.split("/")
        if len(partes) != 2 or info.is_dir() or partes[1] in ("", ".", ".."):  # «factu-main/archivo», nada más
            continue
        nombre = partes[1]
        if nombre.endswith(".py") or nombre in ("app.html", "requirements.txt", "version.json", "LICENSE"):
            if info.file_size > 2_000_000:
                raise NoSePudo("La descarga trae un archivo demasiado grande.")
            archivos[nombre] = z.read(info)
    if not {"app_web.py", "app.html", "version.json", "requirements.txt"} <= archivos.keys():
        raise NoSePudo("La descarga no trae Factu completa. Probá de nuevo en un rato.")
    return archivos


def instalar(datos: Path | None) -> dict:
    """Descarga, prueba e instala la versión nueva en datos/codigo. No reinicia."""
    motivo = motivo_para_no(datos)
    if motivo:
        raise NoSePudo(motivo)
    try:
        r = requests.get(URL_ZIP, timeout=60)
        r.raise_for_status()
    except requests.RequestException:
        raise NoSePudo("No pude descargar la versión nueva. Revisá la conexión a internet.")
    if len(r.content) > MAXIMO:
        raise NoSePudo("La descarga es demasiado grande.")
    archivos = _archivos_del_zip(r.content)

    destino, nuevo, viejo = datos / "codigo", datos / "codigo.nuevo", datos / "codigo.viejo"
    for d in (nuevo, viejo):
        shutil.rmtree(d, ignore_errors=True)
    nuevo.mkdir(parents=True)
    for nombre, contenido in archivos.items():
        (nuevo / nombre).write_bytes(contenido)
    version = version_de(nuevo)
    if version <= version_de(CODIGO):
        shutil.rmtree(nuevo, ignore_errors=True)
        raise NoSePudo("Ya tenés la última versión.")

    # Primero lo que necesite la versión nueva; después, que arranque. Si algo falla, queda la de antes.
    entorno = {**os.environ, "FACTU_DATOS": str(datos)}
    pasos = [([sys.executable, "-m", "pip", "install", "-q", "-r", str(nuevo / "requirements.txt")], 600,
              "No pude instalar lo que necesita la versión nueva. Revisá la conexión a internet."),
             ([sys.executable, "-B", "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import app_web",
               str(nuevo)], 120, "La versión nueva no arranca en esta compu. Seguís con la de antes.")]
    for comando, espera, error in pasos:
        try:
            listo = subprocess.run(comando, env=entorno, capture_output=True, timeout=espera).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            listo = False
        if not listo:
            shutil.rmtree(nuevo, ignore_errors=True)
            raise NoSePudo(error)

    if destino.exists():
        destino.rename(viejo)
    nuevo.rename(destino)
    shutil.rmtree(viejo, ignore_errors=True)
    return {"version": version}


def reiniciar(puerto: int, token: str) -> None:
    """Vuelve a abrir Factu con el código nuevo, en el mismo puerto y con la misma clave de sesión."""
    os.environ.update(FACTU_PUERTO=str(puerto), FACTU_TOKEN=token)
    entrada = Path(os.environ["FACTU_DATOS"]) / "codigo" / "app_web.py"
    args, resto = [], iter(sys.argv[1:])
    for a in resto:
        if a == "--puerto":
            next(resto, None)
        elif not a.startswith("--puerto="):
            args.append(a)
    comando = [sys.executable, "-B", "-u", str(entrada), *args]
    if os.name == "nt":  # en Windows exec no reemplaza el proceso: se abre uno nuevo y este termina
        subprocess.Popen(comando)
        os._exit(0)
    os.execv(sys.executable, comando)
