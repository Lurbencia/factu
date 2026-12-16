#!/bin/bash
# Arma Factu.app. Necesita Python 3.11 o más nuevo y las herramientas de Xcode (xcode-select --install).
set -euo pipefail
cd "$(dirname "$0")/.."
APP=Factu.app
if ! .venv/bin/python -c "import requests, reportlab, cryptography, pypdf" 2>/dev/null; then
  python3 -c "import tomllib" || { echo "Hace falta Python 3.11 o más nuevo."; exit 1; }
  python3 -m venv --clear .venv && .venv/bin/pip install -q -r requirements.txt
fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp emitir_factura_e.py arca.py firmas.py pdf.py app_web.py configuracion.py leer_factura.py actualizar.py version.json app.html requirements.txt "$APP/Contents/Resources/"
.venv/bin/python mac/icono.py "$TMP/1024.png"
mkdir "$TMP/Factu.iconset"
for t in 16 32 128 256 512; do
  sips -z $t $t "$TMP/1024.png" --out "$TMP/Factu.iconset/icon_${t}x${t}.png" >/dev/null
  sips -z $((t*2)) $((t*2)) "$TMP/1024.png" --out "$TMP/Factu.iconset/icon_${t}x${t}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/Factu.iconset" -o "$APP/Contents/Resources/Factu.icns"
cp "$TMP/1024.png" mac/logo.png
swiftc -O mac/Factu.swift -o "$APP/Contents/MacOS/Factu"
cat > "$APP/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Factu</string>
<key>CFBundleIdentifier</key><string>ar.factu.app</string>
<key>CFBundleExecutable</key><string>Factu</string>
<key>CFBundleIconFile</key><string>Factu</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P
codesign --force --sign - "$APP"
echo "Listo: $PWD/$APP"
