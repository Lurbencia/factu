# factu

App para **Mac y Windows** que emite **Facturas E** (exportación de servicios, en dólares) directo contra ARCA, sin intermediarios.

> Proyecto independiente, **no oficial de ARCA**. Se ofrece sin garantías: revisá cada factura antes de emitirla
> y consultá a tu contador.

![ícono](mac/logo.png)

## Así se ve

Capturas con datos inventados.

| Cargás el importe | Revisás antes de emitir |
|---|---|
| <img src="docs/facturar.png" alt="Pantalla principal de Factu" width="280"> | <img src="docs/revisar.png" alt="Resumen de la factura antes de emitir" width="280"> |

<details><summary>La primera vez: la app te guía paso a paso (ver captura)</summary>

<img src="docs/ajustes.png" alt="Configuración inicial" width="480">

</details>

## ¿Es para vos?

Sí, si sos monotributista, cobrás servicios del exterior en dólares y querés emitir tu Factura E desde tu computadora.

- **Gratis y con el código a la vista:** podés ver exactamente qué hace.
- **Sin cuenta ni intermediarios:** no tiene servidores propios; se conecta directo con ARCA y tu clave privada queda en tu computadora.
- **El alta lleva un rato:** hay que sacar un certificado y dar permisos en ARCA con tu clave fiscal. La app te guía, y se hace una sola vez
  (cuando el certificado venza, hay que renovarlo).

No es la única forma gratis de facturar: podés hacerlo a mano en Comprobantes en línea de ARCA, y hay servicios pagos
o con plan gratuito que no requieren certificado. Si preferís no configurar nada, probablemente te convengan más.

## ¿Y mis datos?

- **Nada llega al autor de Factu:** no hay servidor propio, registro ni estadísticas. La app le habla a ARCA, y a GitHub solo para ver si hay una versión nueva.
- **Tu clave privada se genera en tu computadora** y no sale de ahí.
- **No te pide la clave fiscal.** Nadie tiene que pedírtela para usar Factu: si alguien lo hace, desconfiá.
- **Podés revisarlo:** todo el código está en este repositorio.

## Qué hace

- Toma la cotización de ARCA y muestra un resumen antes de emitir.
- Avisa si ya hay una factura en el mes, para no duplicar.
- Si se corta la conexión, averigua si el envío anterior salió antes de reintentar.
- Guarda los PDF (original, duplicado y copia, con QR) en `Facturas AAAA/Factura MM:AAAA.pdf` (en Windows, `MM-AAAA`).
- Clientes guardados y modo prueba (homologación).

No hace facturas A, B o C ni en pesos.

## Instalar en Mac

Necesitás Python 3.11 o más nuevo y las herramientas de Xcode (`xcode-select --install`).

```bash
git clone https://github.com/Lurbencia/factu.git
cd factu
./mac/construir.sh
```

Arrastrá `Factu.app` a Aplicaciones y abrila.

## Instalar en Windows

1. Instalá [Python 3.11 o más nuevo](https://www.python.org/downloads/) marcando **Add python.exe to PATH**.
2. En GitHub, botón **Code → Download ZIP**, y descomprimilo en una carpeta que no vayas a borrar.
3. Doble clic en `Factu.bat`. La primera vez instala lo necesario y abre Factu en tu navegador.

Si Windows muestra «Windows protegió su PC», es porque el archivo no está firmado: revisá que lo bajaste
de este repo y tocá **Más información → Ejecutar de todas formas**. Para cerrar Factu, cerrá la ventana negra.

## La primera vez

La app te guía paso a paso. No necesitás tener `openssl`.

- **Tus datos:** podés autocompletarlos eligiendo el PDF de una factura que ya hayas hecho en ARCA. Se lee en tu computadora y no se guarda.
- **Certificado:** lo sacás en ARCA con tu clave fiscal (eso no se puede evitar). Cuando lo descargás, Factu lo encuentra solo en Descargas.
- **Punto de venta:** Factu le pregunta a ARCA cuáles tenés y lo elegís de una lista.

## Actualizar

Cuando hay una versión nueva, Factu lo avisa arriba al abrirse. Tocás **Actualizar** y se descarga de este repo, se instala y se vuelve a abrir sola. Tus datos y certificados no se tocan.

Si ya la tenías instalada antes de que existiera este botón, actualizala a mano una última vez: en Mac con `git pull` y `./mac/construir.sh`; en Windows, bajando el ZIP de nuevo.

## Tus datos

Todo queda en tu computadora, incluida tu clave privada (`certs/`):

- Mac: `~/Library/Application Support/Factu/`
- Windows: `%LOCALAPPDATA%\Factu\`

**No la compartas ni la subas a ningún lado:** con la clave y el certificado se puede facturar a tu nombre.

## Desarrollo

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt lxml
.venv/bin/python -m unittest discover -b tests
```

Para publicar una versión, subí el número de `version.json` y escribí ahí las novedades: las apps instaladas lo ven al abrirse.

## Licencia

[MIT con Commons Clause](LICENSE): podés usar Factu gratis, también para facturar tu trabajo, y modificarla.
**No podés venderla** ni cobrar por un producto o servicio cuyo valor salga principalmente de ella
(incluye hosting, consultoría o soporte pago sobre Factu). Las versiones publicadas antes de este cambio siguen bajo MIT.
