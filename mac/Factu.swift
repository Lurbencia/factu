// Ventana propia para la interfaz local. El servidor Python vive mientras la app está abierta.
import Cocoa
import WebKit

final class Delegado: NSObject, NSApplicationDelegate, WKUIDelegate {
    var ventana: NSWindow!
    var web: WKWebView!
    var servidor: Process?
    let recursos = Bundle.main.resourceURL!
    let datos = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Factu")

    func applicationDidFinishLaunching(_ n: Notification) {
        armarMenu()
        web = WKWebView(frame: .zero)
        web.uiDelegate = self
        ventana = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 860),
                           styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        ventana.title = "Factu"
        ventana.appearance = NSAppearance(named: .aqua)
        ventana.contentView = web
        ventana.minSize = NSSize(width: 420, height: 500)
        ventana.center()
        ventana.setFrameAutosaveName("Factu")
        ventana.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        aviso("Abriendo…")
        DispatchQueue.global().async { self.arrancar() }
    }

    func aviso(_ texto: String) {
        DispatchQueue.main.async {
            let seguro = texto.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
            self.web.loadHTMLString("<meta charset=utf-8><style>:root{color-scheme:light}body{font:700 16px ui-rounded,-apple-system;color:#0a2e1e;padding:80px 40px;white-space:pre-wrap;text-align:center}</style>\(seguro)", baseURL: nil)
        }
    }

    func correr(_ programa: String, _ args: [String]) -> Int32 {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: programa)
        p.arguments = args
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return -1 }
        p.waitUntilExit()
        return p.terminationStatus
    }

    func arrancar() {
        let fm = FileManager.default
        try? fm.createDirectory(at: datos, withIntermediateDirectories: true)
        let venv = datos.appendingPathComponent("venv")
        let python = venv.appendingPathComponent("bin/python").path
        if correr(python, ["-c", "import requests, reportlab, cryptography, pypdf"]) != 0 {
            aviso("Instalando lo necesario (solo la primera vez, un minuto)…")
            let candidatos = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                              "/Library/Frameworks/Python.framework/Versions/Current/bin/python3", "/usr/bin/python3"]
            guard let base = candidatos.first(where: { correr($0, ["-c", "import tomllib"]) == 0 }) else {
                return aviso("Falta Python 3.11 o más nuevo. Instalalo desde python.org y volvé a abrir Factu.")
            }
            guard correr(base, ["-m", "venv", "--clear", venv.path]) == 0,
                  correr(python, ["-m", "pip", "install", "-q", "-r", recursos.appendingPathComponent("requirements.txt").path]) == 0 else {
                return aviso("No se pudo instalar. Revisá la conexión a internet y volvé a abrir Factu.")
            }
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-B", "-u", recursos.appendingPathComponent("app_web.py").path, "--sin-navegador", "--vigilar-stdin"]
        var entorno = ProcessInfo.processInfo.environment
        entorno["FACTU_DATOS"] = datos.path
        p.environment = entorno
        let salida = Pipe(), errores = Pipe()
        p.standardOutput = salida
        p.standardError = errores
        p.standardInput = Pipe()
        do { try p.run() } catch { return aviso("No se pudo arrancar: \(error.localizedDescription)") }
        servidor = p
        // La primera línea que imprime el servidor trae la dirección con su clave de sesión.
        let texto = String(decoding: salida.fileHandleForReading.availableData, as: UTF8.self)
        if let r = texto.range(of: "http://127\\.0\\.0\\.1:[0-9]+/\\?t=[A-Za-z0-9_-]+", options: .regularExpression),
           let url = URL(string: String(texto[r])) {
            DispatchQueue.main.async { self.web.load(URLRequest(url: url)) }
        } else {
            let detalle = String(decoding: errores.fileHandleForReading.availableData, as: UTF8.self)
            aviso("No se pudo arrancar.\n\n\(detalle.suffix(800))")
        }
    }

    // Sin esto, los confirm() de la página no muestran nada.
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = m
        a.addButton(withTitle: "Aceptar")
        a.addButton(withTitle: "Cancelar")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }

    // Sin esto, los selectores de archivo de la página no abren nada.
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = false
        completionHandler(panel.runModal() == .OK ? panel.urls : nil)
    }

    // Sin menú Edición no funcionan copiar ni pegar en los campos.
    func armarMenu() {
        let barra = NSMenu()
        func menu(_ titulo: String, _ items: [(String, Selector, String)]) {
            let item = NSMenuItem(), sub = NSMenu(title: titulo)
            for (t, accion, tecla) in items { sub.addItem(withTitle: t, action: accion, keyEquivalent: tecla) }
            item.submenu = sub
            barra.addItem(item)
        }
        menu("Factu", [("Cerrar Factu", #selector(NSApplication.terminate(_:)), "q")])
        menu("Edición", [("Deshacer", Selector(("undo:")), "z"), ("Cortar", #selector(NSText.cut(_:)), "x"),
                         ("Copiar", #selector(NSText.copy(_:)), "c"), ("Pegar", #selector(NSText.paste(_:)), "v"),
                         ("Seleccionar todo", #selector(NSText.selectAll(_:)), "a")])
        menu("Ventana", [("Cerrar ventana", #selector(NSWindow.performClose(_:)), "w"),
                         ("Minimizar", #selector(NSWindow.performMiniaturize(_:)), "m")])
        NSApp.mainMenu = barra
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { true }
}

let app = NSApplication.shared
let delegado = Delegado()
app.delegate = delegado
app.setActivationPolicy(.regular)
app.run()
