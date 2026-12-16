"""Botón «Actualizar»: descarga, instala en la carpeta de datos y la app arranca la versión nueva. Sin red."""
import io, json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
sys.path[:0] = [str(REPO)]
import actualizar


def zip_de_github(version=2, extra=None, sin=()):
    """Como el ZIP de GitHub: todo adentro de «factu-main/»."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in REPO.iterdir():
            if f.is_file() and f.name not in sin and f.name != "version.json":
                z.write(f, f"factu-main/{f.name}")
        z.writestr("factu-main/version.json", json.dumps({"version": version, "novedades": "Prueba"}))
        z.writestr("factu-main/tests/no_va.py", "raise SystemExit")
        for nombre, texto in (extra or {}).items():
            z.writestr(nombre, texto)
    return b.getvalue()


class Respuesta:
    def __init__(self, contenido):
        self.content = contenido

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self.content)


class Actualizar(unittest.TestCase):
    def setUp(self):
        self.datos = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.datos)
        self.actual = actualizar.version_de(REPO)
        # Como una app instalada: sin .git (desde una copia del repo, el botón no actualiza).
        instalada = self.datos / "app"
        instalada.mkdir()
        shutil.copy(REPO / "version.json", instalada)
        cambio = mock.patch.object(actualizar, "CODIGO", instalada)
        cambio.start()
        self.addCleanup(cambio.stop)

    def bajar(self, zip_):
        return mock.patch.object(actualizar.requests, "get", return_value=Respuesta(zip_))

    def test_consultar_avisa_si_hay_una_nueva(self):
        nueva = json.dumps({"version": self.actual + 1, "novedades": "Algo nuevo"}).encode()
        with self.bajar(nueva):
            r = actualizar.consultar(self.datos)
        self.assertEqual((r["nueva"], r["novedades"], r["puede"]), (self.actual + 1, "Algo nuevo", True))
        with self.bajar(json.dumps({"version": self.actual}).encode()):
            self.assertIsNone(actualizar.consultar(self.datos)["nueva"])
        with mock.patch.object(actualizar.requests, "get", side_effect=actualizar.requests.ConnectionError):
            self.assertIsNone(actualizar.consultar(self.datos)["nueva"])  # sin internet, sin aviso

    def test_copia_del_codigo_no_se_actualiza_sola(self):
        self.assertTrue(actualizar.motivo_para_no(None))
        (actualizar.CODIGO / ".git").mkdir()
        self.assertIn("git pull", actualizar.motivo_para_no(self.datos))
        with self.assertRaises(actualizar.NoSePudo):
            actualizar.instalar(None)

    def test_instala_en_la_carpeta_de_datos_y_arranca_la_nueva(self):
        marca = "print('VERSION NUEVA', flush=True)\n"
        app_web = (REPO / "app_web.py").read_text(encoding="utf-8")
        app_web = app_web.replace('if __name__ == "__main__":\n    main()', 'if __name__ == "__main__":\n    ' + marca)
        z = zip_de_github(self.actual + 1, {"factu-main/app_web.py": app_web}, sin=("app_web.py",))
        with self.bajar(z):
            self.assertEqual(actualizar.instalar(self.datos), {"version": self.actual + 1})
        codigo = self.datos / "codigo"
        self.assertTrue((codigo / "leer_factura.py").exists())
        self.assertFalse((codigo / "tests").exists() or (codigo / "README.md").exists())
        self.assertFalse((self.datos / "codigo.nuevo").exists())
        salida = subprocess.run([sys.executable, "-B", str(REPO / "app_web.py"), "--sin-navegador"], capture_output=True,
                                text=True, timeout=60, env={**os.environ, "FACTU_DATOS": str(self.datos)})
        self.assertIn("VERSION NUEVA", salida.stdout, salida.stderr)

    def test_no_instala_algo_viejo_roto_o_incompleto(self):
        for z in (zip_de_github(self.actual), b"esto no es un zip", zip_de_github(self.actual + 1, sin=("app.html",)),
                  zip_de_github(self.actual + 1, {"factu-main/app_web.py": "esto no es python ("}, sin=("app_web.py",))):
            with self.bajar(z), self.assertRaises(actualizar.NoSePudo):
                actualizar.instalar(self.datos)
            self.assertFalse((self.datos / "codigo").exists())
            self.assertFalse((self.datos / "codigo.nuevo").exists())

    def test_ignora_archivos_fuera_de_la_raiz(self):
        archivos = actualizar._archivos_del_zip(zip_de_github(9, {"factu-main/../malo.py": "x"}))
        self.assertNotIn("malo.py", archivos)
        self.assertNotIn("no_va.py", archivos)
        with self.assertRaises(actualizar.NoSePudo):  # algo fuera de la carpeta de Factu
            actualizar._archivos_del_zip(zip_de_github(9, {"otro/malo.py": "x"}))

    def test_version_vieja_en_datos_no_pisa_una_app_mas_nueva(self):
        (self.datos / "codigo").mkdir()
        (self.datos / "codigo" / "version.json").write_text('{"version": 0}')
        (self.datos / "codigo" / "app_web.py").write_text("print('VIEJA')")
        salida = subprocess.run([sys.executable, "-B", "-c", "import runpy,sys; sys.argv=['app_web.py','--help']; "
                                 f"runpy.run_path({str(REPO / 'app_web.py')!r}, run_name='__main__')"],
                                capture_output=True, text=True, timeout=60,
                                env={**os.environ, "FACTU_DATOS": str(self.datos)})
        self.assertNotIn("VIEJA", salida.stdout)
        self.assertIn("usage", salida.stdout)


if __name__ == "__main__":
    unittest.main()
