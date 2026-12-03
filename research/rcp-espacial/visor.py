"""Visor en vivo: nube de puntos + grafo de la escena en el navegador, se actualiza solo con cada resultado nuevo.

    python visor.py            # abre http://127.0.0.1:8765/visor/

Sirve la carpeta del proyecto solo en 127.0.0.1. /api/resultados lista los resultados (el mas nuevo primero)
y /api/estado devuelve en que va la grabacion o el escaneo (trabajo/pipeline.json).
Si un resultado viejo no tiene los archivos del visor, los genera en segundo plano.
"""
import json
import threading
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PUERTO = 8765


def resultados():
    filas = []
    for d in (RAIZ / "resultados").glob("*"):
        e = d / "estado_del_mundo.json"
        if e.exists():
            filas.append(dict(nombre=d.name, mtime=e.stat().st_mtime, visor=(d / "visor_nube.bin").exists(),
                              tipo="escaneo" if (d / "nube.npz").exists() else "foto"))
    return sorted(filas, key=lambda f: -f["mtime"])


def completar_viejos():
    import sys
    sys.path.insert(0, str(RAIZ))
    for f in resultados():
        if f["visor"]:
            continue
        d = RAIZ / "resultados" / f["nombre"]
        try:
            if (d / "nube.npz").exists():
                import nube_estado
                nube_estado.procesar_nube(d)
            elif (d / "mapas.npz").exists():
                import estado_mundo
                estado_mundo.procesar(d)
            print("visor generado para", f["nombre"], flush=True)
        except Exception as ex:
            print("no pude generar el visor de", f["nombre"], ex, flush=True)


class Manejador(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/resultados"):
            return self.json(resultados())
        if self.path.startswith("/api/estado"):
            p = RAIZ / "trabajo" / "pipeline.json"
            return self.json(json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})
        return super().do_GET()

    def json(self, obj):
        datos = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *a):
        pass


def main():
    threading.Thread(target=completar_viejos, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PUERTO), partial(Manejador, directory=str(RAIZ)))
    url = f"http://127.0.0.1:{PUERTO}/visor/"
    print("visor en", url, flush=True)
    webbrowser.open(url)
    srv.serve_forever()


if __name__ == "__main__":
    main()
