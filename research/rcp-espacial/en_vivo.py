"""Puerto en vivo: la imagen, lo que ve la camara del celular en tiempo real, el mapa y donde sacar la siguiente foto.

    python en_vivo.py                       # abre http://127.0.0.1:8766 en el PC y la camara en el celular
    python en_vivo.py --sin-procesar        # sin mandar las fotos a Kaggle (solo vista, guia de giro y fotos)
    python en_vivo.py --sin-celular         # solo el servidor del PC

Como llega la camara: el celular abre en Chrome http://localhost:8766/celular. Ese "localhost" del celular es el
PC gracias a `adb reverse` (por wifi), y por ser localhost Chrome deja usar la camara sin HTTPS.
- La vista en vivo son ~8 cuadros por segundo achicados, solo para mirar: viven en memoria, el ultimo reemplaza
  al anterior, y ninguno se guarda ni sale del PC.
- "Sacar foto" toma una FOTO completa con ImageCapture.takePhoto() (no un cuadro de la vista), junto con el rumbo
  y la inclinacion del celular (giroscopio y gravedad), y la guarda en fotos/.
- Cada foto pasa a guiado.py: la guia de la siguiente toma sale al tiro (planificador.py) y la foto se procesa en
  el kernel privado de Kaggle (CPU) para el mapa en vivo (mapa_vivo.py).
El servidor escucha solo en 127.0.0.1.
"""
import argparse
import io
import json
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RAIZ = Path(__file__).resolve().parent
PUERTO = 8766
MAX_CUADRO = 2 * 1024 * 1024
MAX_FOTO = 30 * 1024 * 1024
JPEG = b"\xff\xd8"


class Vivo:
    """Estado compartido entre el celular (que manda) y las paginas del PC (que miran)."""

    def __init__(self, carpeta_fotos, imagen=None):
        self.cond = threading.Condition()
        self.cuadro, self.n, self.t = None, 0, 0.0
        self.llegadas = deque(maxlen=24)
        self.orientacion = None
        self.carpeta = Path(carpeta_fotos)
        self.imagen = Path(imagen) if imagen else None
        self.n_imagen = 0
        self.info_imagen = {}
        self.al_guardar = None          # guiado.Escaneo.nueva_foto
        self.guia = {"tipo": "primera", "mensaje": "Saca la primera foto.", "n_fotos": 0, "avisos": [], "tomas": []}
        self.mapa = None
        self.depto = False              # --depto: la pagina del celular pide la pieza, el punto y si es foto de puerta
        self.nube = None                # bytes: xyz float32 y despues rgb uint8 (la maqueta 3D, guiado.py)

    def poner_cuadro(self, datos, orientacion=None):
        with self.cond:
            self.cuadro, self.n, self.t = datos, self.n + 1, time.time()
            self.llegadas.append(self.t)
            if orientacion:
                self.orientacion = orientacion
            self.cond.notify_all()

    def esperar_cuadro(self, ultimo, espera):
        with self.cond:
            self.cond.wait_for(lambda: self.n != ultimo and self.cuadro is not None, timeout=espera)
            return (self.cuadro, self.n) if self.n != ultimo else (None, ultimo)

    def guardar_foto(self, datos, meta=None):
        self.carpeta.mkdir(parents=True, exist_ok=True)
        nombre = "vivo_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3] + ".jpg"
        ruta = self.carpeta / nombre
        info = {"nombre": nombre, **datos_de_foto(datos), **(meta or {})}
        ruta.write_bytes(datos)
        # rumbo, inclinacion y sesion al lado de la foto: si el servidor se reinicia, la ronda no se pierde
        ruta.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        with self.cond:
            self.imagen, self.info_imagen = ruta, info
            self.n_imagen += 1
        if self.al_guardar:
            try:   # la foto ya quedo guardada: si falla la guia, que no se pierda la respuesta al celular
                self.al_guardar(info)
            except Exception as e:
                print("la guia fallo con esta foto:", repr(e), flush=True)
        return info

    def publicar(self, guia, mapa, nube=None):
        with self.cond:
            self.guia, self.mapa, self.nube = guia, mapa, nube

    def estado(self):
        with self.cond:
            ahora = time.time()
            recientes = [t for t in self.llegadas if ahora - t < 3]
            fps = (len(recientes) - 1) / (recientes[-1] - recientes[0]) if len(recientes) > 2 else 0.0
            return {"conectado": self.n > 0 and ahora - self.t < 2.0, "cuadros": self.n, "fps": round(fps, 1),
                    "orientacion": self.orientacion, "imagen": self.imagen.name if self.imagen else None,
                    "n_imagen": self.n_imagen, "info_imagen": self.info_imagen}


def datos_de_foto(datos):
    """Tamano (ya enderezada), focal de 35 mm y FOV horizontal desde el EXIF, si vienen. Solo lee la cabecera."""
    import math
    from PIL import Image
    img = Image.open(io.BytesIO(datos))
    ancho, alto = img.size
    exif = img.getexif()
    if exif.get(0x0112) in (5, 6, 7, 8):     # la orientacion la gira 90 grados
        ancho, alto = alto, ancho
    f35 = exif.get_ifd(0x8769).get(0xA405) or exif.get(0xA405)
    fov = None
    if f35:   # como correr.fov_desde_exif: diagonal de 35 mm = 43,27 mm
        ancho_eq = 43.27 * ancho / math.hypot(ancho, alto)
        fov = round(math.degrees(2 * math.atan(ancho_eq / 2 / float(f35))), 2)
    return {"ancho": ancho, "alto": alto, "fov_x": fov, "focal35": int(f35) if f35 else None}


def numeros(q, claves):
    import math
    try:
        v = {k: float(q[k][0]) for k in claves} if all(k in q for k in claves) else None
    except ValueError:
        return None
    return v if v and all(math.isfinite(x) for x in v.values()) else None


def texto_corto(q, clave, maximo=40):
    """Un campo de texto del celular (pieza, punto): solo letras, numeros, espacio, guion y guion bajo."""
    import re
    if clave not in q:
        return None
    t = re.sub(r"[^\w \-]", "", q[clave][0], flags=re.UNICODE).strip()[:maximo]
    return t or None


class Manejador(BaseHTTPRequestHandler):
    vivo: Vivo = None

    def do_GET(self):
        ruta = urlparse(self.path).path
        if ruta == "/":
            return self.enviar(200, ESCRITORIO.encode("utf-8"), "text/html; charset=utf-8")
        if ruta == "/celular":
            html = CELULAR.replace("const DEPTO = false;", "const DEPTO = true;") if self.vivo.depto else CELULAR
            return self.enviar(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if ruta == "/api/estado":
            return self.json(self.vivo.estado())
        if ruta == "/api/guia":
            return self.json(self.vivo.guia)
        if ruta == "/api/mapa":
            return self.json(self.vivo.mapa)
        if ruta == "/api/nube.bin":
            nube = self.vivo.nube
            if not nube:
                return self.enviar(404, b"sin nube", "text/plain")
            return self.enviar(200, nube, "application/octet-stream")
        if ruta == "/api/imagen":
            img = self.vivo.imagen
            if img is None or not img.exists():
                return self.enviar(404, b"sin imagen", "text/plain")
            return self.enviar(200, img.read_bytes(), "image/jpeg")
        if ruta == "/api/en-vivo.mjpg":
            return self.flujo()
        return self.enviar(404, b"no existe", "text/plain")

    def do_POST(self):
        url = urlparse(self.path)
        maximo = {"/api/cuadro": MAX_CUADRO, "/api/foto": MAX_FOTO}.get(url.path)
        if maximo is None:
            return self.enviar(404, b"no existe", "text/plain")
        try:
            largo = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            return self.enviar(400, b"Content-Length invalido", "text/plain")
        if largo > maximo:
            resto = min(largo, 64 * 1024 * 1024)   # se descarta para que el cliente alcance a leer el 413
            while resto > 0:
                trozo = self.rfile.read(min(resto, 65536))
                if not trozo:
                    break
                resto -= len(trozo)
            self.close_connection = True
            return self.enviar(413, b"demasiado grande", "text/plain")
        datos = self.rfile.read(largo)
        if not datos.startswith(JPEG):
            return self.enviar(400, b"se espera un JPEG", "text/plain")
        q = parse_qs(url.query)
        orientacion = numeros(q, ("rumbo", "cabeceo"))
        if url.path == "/api/cuadro":
            self.vivo.poner_cuadro(datos, orientacion)
            return self.enviar(204, b"", None)
        meta = {"rumbo": None, "cabeceo": None, **(orientacion or {}), "sesion": q.get("sesion", [None])[0]}
        for clave in ("pieza", "punto"):           # modo departamento (en_vivo.py --depto); sin ellos, como antes
            if texto_corto(q, clave) is not None:
                meta[clave] = texto_corto(q, clave)
        if "puerta" in q:
            meta["puerta"] = q["puerta"][0] in ("1", "true", "si")
        try:
            info = self.vivo.guardar_foto(datos, meta)
        except Exception as e:  # una foto ilegible no debe botar el servidor
            return self.enviar(400, f"foto ilegible: {e}".encode("utf-8"), "text/plain; charset=utf-8")
        print(f"foto guardada: fotos/{info['nombre']} {info['ancho']}x{info['alto']}, "
              + (f"FOV {info['fov_x']} grados (EXIF, {info['focal35']} mm)" if info["fov_x"] else "sin focal en el EXIF")
              + (f", rumbo {info['rumbo']:.0f}, abajo {info['cabeceo']:.0f}" if info["rumbo"] is not None else ""),
              flush=True)
        return self.json(info)

    def flujo(self):
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=cuadro")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        ultimo = -1
        try:
            while True:
                datos, ultimo = self.vivo.esperar_cuadro(ultimo, 5.0)
                if datos is None:   # sin cuadros: un salto de linea entre partes avisa si la pagina se fue
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(b"--cuadro\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(datos)).encode() + b"\r\n\r\n" + datos + b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def json(self, obj):
        return self.enviar(200, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def enviar(self, codigo, datos, tipo):
        self.send_response(codigo)
        if tipo:
            self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if datos:
            self.wfile.write(datos)

    def log_message(self, *a):
        pass


def crear_servidor(vivo, puerto=PUERTO):
    manejador = type("ManejadorVivo", (Manejador,), {"vivo": vivo})
    srv = ThreadingHTTPServer(("127.0.0.1", puerto), manejador)
    srv.daemon_threads = True
    return srv


def imagen_inicial():
    """La foto A: la mas nueva de fotos/ que no salio de este puerto."""
    fotos = sorted((p for p in (RAIZ / "fotos").glob("*.jp*g") if not p.name.startswith("vivo_")),
                   key=lambda p: p.stat().st_mtime)
    return fotos[-1] if fotos else None


PASOS = """
El celular no esta conectado. Para conectarlo:
  1. Celular y PC en la misma wifi.
  2. En el celular: Ajustes > Opciones de desarrollador > Depuracion inalambrica > activar.
  3. Si ya lo vinculaste antes, se conecta solo (esto reintenta cada 10 s).
     Si no conecta: en Depuracion inalambrica toca "Vincular dispositivo con codigo de vinculacion"
     y, en otra consola:  python foto_telefono.py --vincular CODIGO  (agrega --ip IP:PUERTO si no lo encuentra)
La pagina del PC ya esta abierta y queda esperando al celular.
"""


def preparar_celular(puerto, codigo=None, ip=None, avisar=True):
    import foto_telefono as ft
    try:
        if codigo:
            ft.vincular(codigo, ip)
        else:
            ft.conectar()
    except SystemExit as e:
        if avisar:
            print(e, PASOS, flush=True)
        return False
    r = ft.adb("reverse", f"tcp:{puerto}", f"tcp:{puerto}", check=False)
    if r.returncode != 0:
        print("adb reverse fallo:", (r.stderr or r.stdout).strip(), flush=True)
        return False
    url = f"http://localhost:{puerto}/celular"
    ft.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
    r = ft.adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", url, "-p", "com.android.chrome",
               check=False)
    if r.returncode != 0 or "Error" in r.stdout + r.stderr:
        ft.adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", url, check=False)
    print(f"celular conectado; en su Chrome se abrio {url} (acepta el permiso de camara)", flush=True)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--puerto", type=int, default=PUERTO)
    ap.add_argument("--imagen", help="imagen de la izquierda al partir (por defecto, la foto A de fotos/)")
    ap.add_argument("--sin-celular", action="store_true")
    ap.add_argument("--sin-procesar", action="store_true", help="no mandar las fotos al kernel de Kaggle")
    ap.add_argument("--sin-abrir", action="store_true", help="no abrir la pagina en el navegador del PC")
    ap.add_argument("--retomar", action="store_true", help="seguir la ultima ronda de fotos (tras un reinicio)")
    ap.add_argument("--vincular", metavar="CODIGO")
    ap.add_argument("--ip", help="IP:PUERTO de la ventana de vinculacion, si no lo encuentra solo")
    ap.add_argument("--depto", action="store_true",
                    help="modo departamento: la pagina del celular pide pieza, punto y foto de puerta (docs/captura_depto.md)")
    a = ap.parse_args()
    sys.path.insert(0, str(RAIZ))
    vivo = Vivo(RAIZ / "fotos", Path(a.imagen) if a.imagen else imagen_inicial())
    vivo.depto = a.depto
    import guiado
    escaneo = guiado.Escaneo(vivo, procesar=not a.sin_procesar)
    vivo.al_guardar = escaneo.nueva_foto
    if a.retomar:
        escaneo.retomar()
    srv = crear_servidor(vivo, a.puerto)
    url = f"http://127.0.0.1:{a.puerto}/"
    print("puerto en vivo:", url, "| imagen:", vivo.imagen,
          "| fotos a Kaggle (CPU, privado):", "no" if a.sin_procesar else "si", flush=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not a.sin_abrir:
        webbrowser.open(url)
    if not a.sin_celular:
        def insistir():  # reintenta solo: basta con activar la depuracion inalambrica en el celular
            primera = True
            while not preparar_celular(a.puerto, a.vincular if primera else None, a.ip, avisar=primera):
                if primera:
                    print("reintento cada 10 s hasta que aparezca el celular...", flush=True)
                primera = False
                time.sleep(10)
        threading.Thread(target=insistir, daemon=True).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.shutdown()


ESCRITORIO = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Escaneo guiado en vivo</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Ccircle cx='8' cy='8' r='6' fill='%2316a34a'/%3E%3C/svg%3E">
<style>
:root{--fondo:#f4f5f7;--texto:#1d2330;--suave:#5b6577;--borde:#d5d9e0;--tarjeta:#fff;--panel:#0b0d11;--ok:#16a34a;--espera:#d97706;--malo:#dc2626}
@media (prefers-color-scheme: dark){:root{--fondo:#12151b;--texto:#e6e9ef;--suave:#9aa3b2;--borde:#2c323d;--tarjeta:#1a1f27}}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
header{padding:14px 16px 4px;display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline}
h1{font-size:18px;margin:0}
#estado{font-size:14px;color:var(--suave)}
#estado b{color:var(--espera)} #estado b.ok{color:var(--ok)}
#guia{margin:8px 16px 0;padding:10px 14px;border-radius:10px;background:var(--tarjeta);border:1px solid var(--borde)}
#guia .msg{font-size:16px;font-weight:600}
#guia .det{font-size:13px;color:var(--suave);margin-top:4px}
#guia .aviso{font-size:13px;color:var(--malo);margin-top:4px}
.tres{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;padding:12px 16px 18px}
figure{margin:0;display:flex;flex-direction:column;gap:6px;min-width:0}
.panel{height:min(44vh,560px);border-radius:10px;overflow:hidden;border:1px solid var(--borde);background:var(--panel);
  position:relative;display:grid;place-items:center}
#panel3d canvas{position:absolute;inset:0}
.botones{display:inline-flex;gap:6px;margin-left:8px}
.botones button{font:inherit;font-size:12px;color:var(--texto);background:var(--tarjeta);border:1px solid var(--borde);
  border-radius:999px;padding:2px 10px;cursor:pointer}
.panel img{width:100%;height:100%;object-fit:contain;display:block}
.panel canvas{width:100%;height:100%;display:block}
figcaption{font-size:13px;color:var(--suave);min-height:1.4em}
.aviso-panel{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:24px;color:#cfd5df;
  font-size:14px;line-height:1.6}
.aviso-panel[hidden]{display:none}
.leyenda{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;color:var(--suave)}
.leyenda i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
@media (max-width:900px){.tres{grid-template-columns:1fr}.panel{height:auto;aspect-ratio:3/4}#panel3d{aspect-ratio:1}}
</style>
</head>
<body>
<header><h1>Escaneo guiado en vivo</h1><span id="estado">Celular: <b>esperando</b></span></header>
<div id="guia"><div class="msg" id="guia-msg">Saca la primera foto.</div><div class="det" id="guia-det"></div>
  <div class="aviso" id="guia-aviso"></div></div>
<div class="tres">
  <figure><div class="panel"><img id="imagen" alt="Última foto" src="/api/imagen"></div>
    <figcaption id="pie-imagen">Foto A (de antes)</figcaption></figure>
  <figure><div class="panel"><img id="vivo" alt="Cámara del celular en vivo" src="/api/en-vivo.mjpg">
    <div class="aviso-panel" id="aviso">Esperando al celular.<br>Activa la depuración inalámbrica: se conecta solo.</div></div>
    <figcaption id="pie-vivo">En vivo</figcaption></figure>
  <figure><div class="panel"><canvas id="mapa" aria-label="Mapa del piso visto desde arriba"></canvas></div>
    <figcaption><span id="pie-mapa">Mapa desde arriba</span>
      <span class="leyenda"><span><i style="background:#22c55e"></i>piso libre</span><span><i style="background:#60a5fa"></i>ocupado</span>
      <span><i style="background:#ef4444"></i>peligro</span><span><i style="background:#2a303b;border:1px solid #556"></i>desconocido</span>
      <span><i style="background:#06b6d4"></i>zona RCP</span><span><i style="background:#facc15"></i>siguiente foto</span></span>
    </figcaption></figure>
  <figure><div class="panel" id="panel3d"><div class="aviso-panel" id="aviso3d">La maqueta 3D se arma con cada foto que
    vuelve de Kaggle.<br>Saca la primera foto.</div></div>
    <figcaption><span id="pie-3d">Maqueta 3D</span><span class="botones"><button id="ver-camara">En diagonal</button>
      <button id="ver-arriba">Desde arriba</button><button id="ver-techo">Mostrar techo</button></span></figcaption></figure>
</div>
<script>
const $ = (id) => document.getElementById(id);
let nImagen = 0, guia = null, mapa = null, firmaMapa = "";
$("vivo").onerror = () => setTimeout(() => { $("vivo").src = "/api/en-vivo.mjpg?" + Date.now(); }, 1000);
const COLORES = [[42, 48, 59], [34, 197, 94], [96, 165, 250], [239, 68, 68]];

function dibujarMapa() {
  const cv = $("mapa"), dpr = devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0b0d11"; ctx.fillRect(0, 0, W, H);
  if (!mapa) return;
  const anchoM = mapa.nx * mapa.celda, altoM = mapa.ny * mapa.celda;
  const s = Math.min((W - 20) / anchoM, (H - 20) / altoM);
  const ox = (W - anchoM * s) / 2, oy = (H - altoM * s) / 2;
  const aPx = (x, y) => [ox + (x - mapa.x0) * s, oy + (mapa.y0 + altoM - y) * s];   // y del mapa hacia arriba
  const cod = Uint8Array.from(atob(mapa.codigos), (c) => c.charCodeAt(0));
  const img = new ImageData(mapa.nx, mapa.ny);
  for (let iy = 0; iy < mapa.ny; iy++) for (let ix = 0; ix < mapa.nx; ix++) {
    const c = COLORES[cod[iy * mapa.nx + ix]] || COLORES[0], k = ((mapa.ny - 1 - iy) * mapa.nx + ix) * 4;
    img.data[k] = c[0]; img.data[k + 1] = c[1]; img.data[k + 2] = c[2]; img.data[k + 3] = 255;
  }
  const off = document.createElement("canvas"); off.width = mapa.nx; off.height = mapa.ny;
  off.getContext("2d").putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, ox, oy, anchoM * s, altoM * s);
  ctx.strokeStyle = "#06b6d4"; ctx.lineWidth = 2;
  for (const z of mapa.zonas || []) {
    ctx.beginPath(); z.esquinas.forEach(([x, y], i) => { const [px, py] = aPx(x, y); i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
    ctx.closePath(); ctx.stroke();
  }
  const flecha = (x, y, rumbo, color, largo) => {
    const [px, py] = aPx(x, y), a = rumbo * Math.PI / 180, dx = Math.sin(a), dy = -Math.cos(a);
    ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 2.5;
    ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(px + dx * largo, py + dy * largo); ctx.stroke();
    ctx.beginPath(); ctx.arc(px, py, 4.5, 0, 2 * Math.PI); ctx.fill();
  };
  const L = Math.max(18, 0.6 * s);
  (mapa.camaras || []).forEach((c, i) => flecha(c.x, c.y, c.rumbo, c.procesada ? "#ffffff" : "#9aa3b2", L));
  if (guia && guia.rumbo_mapa != null && mapa.camaras.length) {
    const ult = mapa.camaras[mapa.camaras.length - 1];
    flecha(ult.x, ult.y, guia.rumbo_mapa, "#facc15", L * 1.6);
  }
  $("pie-mapa").textContent = `Mapa desde arriba · ${mapa.fotos_en_mapa} de ${mapa.camaras.length} fotos procesadas · ` +
    `${mapa.libre_m2} m² de piso libre` + ((mapa.zonas || []).length ? ` · ${mapa.zonas.length} zona(s) RCP` : "");
}
new ResizeObserver(dibujarMapa).observe($("mapa"));

async function revisar() {
  try {
    const [e, g, m] = await Promise.all(["/api/estado", "/api/guia", "/api/mapa"].map((u) => fetch(u, { cache: "no-store" }).then((r) => r.json())));
    $("estado").innerHTML = e.conectado ? `Celular: <b class="ok">conectado</b> · ${e.fps} cuadros/s`
      : `Celular: <b>${e.cuadros ? "sin señal" : "esperando"}</b>`;
    $("aviso").hidden = e.conectado;
    if (e.orientacion) $("pie-vivo").textContent = `En vivo · apuntando ${e.orientacion.cabeceo.toFixed(0)}° hacia abajo`;
    if (e.n_imagen !== nImagen) {
      nImagen = e.n_imagen;
      $("imagen").src = "/api/imagen?" + nImagen;
      const i = e.info_imagen;
      $("pie-imagen").textContent = `Última foto · ${i.ancho}×${i.alto} · ` + (i.fov_x ? `FOV ${i.fov_x}° (${i.focal35} mm)` : "sin focal en el EXIF");
    }
    guia = g;
    $("guia-msg").textContent = g.mensaje;
    const estados = (g.tomas || []).map((t, k) => `foto ${k + 1}: ${t.estado}`).join(" · ");
    $("guia-det").textContent = (g.n_fotos ? `${g.n_fotos} foto(s) · ` : "") + estados;
    $("guia-aviso").textContent = [...(g.avisos || []), ...(g.tomas || []).filter((t) => t.error).map((t) => `${t.nombre}: ${t.error}`)].join(" · ");
    const firma = m ? m.codigos.length + ":" + m.camaras.length + ":" + m.fotos_en_mapa + ":" + g.rumbo_mapa : "";
    if (firma !== firmaMapa) { firmaMapa = firma; mapa = m; dibujarMapa(); }
    avance3d(g, m);
    dispatchEvent(new CustomEvent("escaneo", { detail: { guia: g, mapa: m } }));
  } catch (err) {
    $("estado").innerHTML = "PC: <b>servidor detenido</b>";
  }
}
const reloj = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
function avance3d(g, m) {   // que se ve mientras Kaggle calcula: en que va cada foto y hace cuanto
  const tomas = g.tomas || [], n = m && m.nube ? m.nube.n : 0, ahora = Date.now() / 1000;
  const linea = (t, k) => `foto ${k + 1}: ${t.estado}` + (t.estado === "procesando en Kaggle" && t.inicio
    ? ` · ${reloj(ahora - t.inicio)}` : "");
  const pendientes = tomas.map(linea).filter((_, k) => tomas[k].estado !== "lista");
  $("aviso3d").hidden = n > 0;
  if (!n) $("aviso3d").innerHTML = "La maqueta 3D se arma con cada foto que vuelve de Kaggle (unos minutos por foto)." +
    "<br>" + (tomas.length ? pendientes.join("<br>") : "Saca la primera foto.");
  $("pie-3d").textContent = n ? `Maqueta 3D · ${m.nube.version} foto(s) · ${(n / 1000).toFixed(0)} mil puntos` +
    (pendientes.length ? " · " + pendientes.join(" · ") : "") : "Maqueta 3D";
}
setInterval(revisar, 800);
revisar();
</script>
<script type="importmap">
{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js",
"three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
// la nube llega en el marco del mapa (x derecha, y adelante desde la primera foto, z arriba) -> three.js (y arriba)
const P = (x, y, z) => new THREE.Vector3(x, z, -y);
const LIN = new Float32Array(256).map((_, v) => { const s = v / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
const caja = document.getElementById("panel3d");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
caja.prepend(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0d11);
scene.add(new THREE.GridHelper(16, 16, 0x475569, 0x1e293b));   // celdas de 1 m
const cam = new THREE.PerspectiveCamera(60, 1, 0.01, 200);
const ctl = new OrbitControls(cam, renderer.domElement);
ctl.enableDamping = true;
function tam() {
  const w = caja.clientWidth, h = caja.clientHeight;
  renderer.setSize(w, h); cam.aspect = w / h; cam.updateProjectionMatrix();
}
new ResizeObserver(tam).observe(caja); tam();
let puntos = null, extras = null, version = -1, cargando = false, firma = "", centro = P(0, 2, 0.4), lado = 4;
const material = new THREE.PointsMaterial({ size: 0.012, vertexColors: true });

// maqueta de casa de munecas: se mira desde arriba en diagonal, sin techo, y solo la pieza (no lo que se ve por la
// ventana: mas alla de RADIO_PIEZA desde donde sacaste las fotos no sirve para la RCP y la profundidad ahi es mala)
const TECHO = 1.9, RADIO_PIEZA = 6.0;
let conTecho = false, ultimoBuf = null;
function vistaCamara() {
  cam.position.set(centro.x, lado * 0.9 + 2.5, centro.z + lado * 0.8 + 1.5); ctl.target.copy(centro); ctl.update();
}
function vistaArriba() {
  cam.position.set(centro.x, lado * 1.3 + 1, centro.z + 0.01); ctl.target.set(centro.x, 0, centro.z); ctl.update();
}
document.getElementById("ver-camara").onclick = vistaCamara;
document.getElementById("ver-arriba").onclick = vistaArriba;
document.getElementById("ver-techo").onclick = (e) => {
  conTecho = !conTecho; e.target.textContent = conTecho ? "Quitar techo" : "Mostrar techo";
  if (ultimoBuf) construirNube(ultimoBuf);
};
vistaCamara();

async function cargarNube() {
  let buf = null;
  try { buf = await fetch("/api/nube.bin", { cache: "no-store" }).then((r) => r.ok ? r.arrayBuffer() : null); }
  catch (e) { buf = null; }
  if (!buf) return false;
  ultimoBuf = buf;
  construirNube(buf);
  return true;
}

function construirNube(buf) {
  const n = buf.byteLength / 15, xyz = new Float32Array(buf, 0, n * 3), rgb = new Uint8Array(buf, n * 12, n * 3);
  const pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
  let m = 0;
  for (let i = 0; i < n; i++) {
    const x = xyz[3 * i], y = xyz[3 * i + 1], z = xyz[3 * i + 2];
    if ((!conTecho && z > TECHO) || Math.hypot(x, y) > RADIO_PIEZA) continue;
    pos[3 * m] = x; pos[3 * m + 1] = z; pos[3 * m + 2] = -y;
    col[3 * m] = LIN[rgb[3 * i]]; col[3 * m + 1] = LIN[rgb[3 * i + 1]]; col[3 * m + 2] = LIN[rgb[3 * i + 2]];
    m++;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos.slice(0, 3 * m), 3));
  g.setAttribute("color", new THREE.BufferAttribute(col.slice(0, 3 * m), 3));
  g.computeBoundingBox();
  const primera = !puntos;
  if (puntos) { scene.remove(puntos); puntos.geometry.dispose(); }
  puntos = new THREE.Points(g, material);
  scene.add(puntos);
  const b = g.boundingBox;
  centro = new THREE.Vector3((b.min.x + b.max.x) / 2, 0.4, (b.min.z + b.max.z) / 2);
  lado = Math.max(b.max.x - b.min.x, b.max.z - b.min.z, 2);
  if (primera) vistaCamara();
}

function dibujarExtras(guia, mapa) {   // camaras de cada foto, hacia donde va la siguiente y las zonas de RCP
  if (extras) { scene.remove(extras); extras.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); }
  extras = new THREE.Group(); scene.add(extras);
  const linea = (a, b, color) => new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]),
    new THREE.LineBasicMaterial({ color, depthTest: false }));
  const flecha = (x, y, rumbo, color, largo) => {
    const a = rumbo * Math.PI / 180, o = P(x, y, 1.2);
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.03, 14, 10), new THREE.MeshBasicMaterial({ color, depthTest: false }));
    m.position.copy(o); extras.add(m);
    extras.add(linea(o, P(x + largo * Math.sin(a), y + largo * Math.cos(a), 1.2), color));
  };
  for (const c of mapa.camaras || []) flecha(c.x, c.y, c.rumbo, c.procesada ? "#ffffff" : "#9aa3b2", 0.5);
  const ult = (mapa.camaras || []).at(-1);
  if (ult && guia.rumbo_mapa != null) flecha(ult.x, ult.y, guia.rumbo_mapa, "#facc15", 0.9);
  for (const z of mapa.zonas || []) {
    extras.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(z.esquinas.map(([x, y]) => P(x, y, 0.02))),
      new THREE.LineBasicMaterial({ color: "#06b6d4" })));
  }
}

addEventListener("escaneo", (e) => {
  const { guia, mapa } = e.detail;
  if (!mapa) return;
  const f = JSON.stringify([mapa.camaras, mapa.zonas, guia.rumbo_mapa]);
  if (f !== firma) { firma = f; dibujarExtras(guia, mapa); }
  if (mapa.nube && mapa.nube.n && mapa.nube.version !== version && !cargando) {
    cargando = true;
    const v = mapa.nube.version;
    cargarNube().then((ok) => { if (ok) version = v; cargando = false; });   // si fallo, reintenta en la proxima vuelta
  }
});
renderer.setAnimationLoop(() => { ctl.update(); renderer.render(scene, cam); });
</script>
</body>
</html>
"""

CELULAR = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Cámara para el PC</title>
<link rel="icon" href="data:,">
<style>
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#000;color:#fff;font:16px/1.4 system-ui,sans-serif;overflow:hidden}
video{position:fixed;inset:0;width:100%;height:100%;object-fit:cover}
#arriba{position:fixed;left:0;right:0;top:0;padding:calc(12px + env(safe-area-inset-top)) 14px 18px;
  background:linear-gradient(#000c,transparent);text-align:center}
#msg{font-size:15px;text-shadow:0 1px 2px #000}
#hud{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);text-align:center;pointer-events:none}
#flecha{font-size:84px;line-height:1;text-shadow:0 2px 6px #000;color:#facc15}
#cuanto{font-size:22px;font-weight:700;text-shadow:0 1px 4px #000}
#hud.listo #flecha,#hud.listo #cuanto{color:#22c55e}
#barra{position:fixed;left:0;right:0;bottom:0;padding:16px 16px calc(20px + env(safe-area-inset-bottom));
  display:flex;flex-direction:column;align-items:center;gap:10px;background:linear-gradient(transparent,#000c)}
#estado{font-size:14px;text-align:center;text-shadow:0 1px 2px #000}
#foto{width:78px;height:78px;border-radius:50%;border:5px solid #fff;background:#ffffff33;font-size:0}
#foto:active{transform:scale(.94)} #foto:disabled{opacity:.4}
#depto{display:flex;gap:8px;justify-content:center;align-items:center;margin-top:8px;flex-wrap:wrap}
#depto input[type=text]{font-size:16px;padding:6px 8px;border-radius:8px;border:1px solid #fff8;background:#000a;
  color:#fff;width:9em} #depto #punto{width:4em}
#depto label{font-size:15px;padding:6px 10px;border-radius:8px;border:1px solid #fff8;background:#000a}
#depto label:has(input:checked){background:#facc15;color:#000;border-color:#facc15}
</style>
</head>
<body>
<video id="v" autoplay playsinline muted></video>
<div id="arriba"><div id="msg">Conectando…</div>
<div id="depto" hidden><input type="text" id="pieza" placeholder="pieza" maxlength="40" autocomplete="off">
<input type="text" id="punto" placeholder="punto" maxlength="8" autocomplete="off">
<label><input type="checkbox" id="puerta"> foto de puerta</label></div></div>
<div id="hud" hidden><div id="flecha"></div><div id="cuanto"></div></div>
<div id="barra"><div id="estado">Abriendo la cámara…</div><button id="foto" aria-label="Sacar foto">Sacar foto</button></div>
<script>
const v = document.getElementById("v"), boton = document.getElementById("foto");
const DEPTO = false;   // en_vivo.py --depto lo cambia: pieza, punto y foto de puerta van con cada foto
const campo = (id) => document.getElementById(id);
if (DEPTO) {
  campo("depto").hidden = false;
  for (const id of ["pieza", "punto"]) {
    try { campo(id).value = localStorage.getItem("depto_" + id) || ""; } catch (e) {}
    campo(id).onchange = () => { try { localStorage.setItem("depto_" + id, campo(id).value); } catch (e) {} };
  }
}
const extraDepto = () => {
  if (!DEPTO) return "";
  let q = "";
  for (const id of ["pieza", "punto"]) {
    const t = campo(id).value.trim();
    if (t) q += `&${id}=${encodeURIComponent(t)}`;
  }
  return q + (campo("puerta").checked ? "&puerta=1" : "");
};
const estado = (t) => { document.getElementById("estado").textContent = t; };
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const sesion = Math.random().toString(36).slice(2, 10);
let capturador = null, enviados = 0, orient = null, guia = null;

// rumbo (derecha +) y cabeceo (abajo +) de la camara trasera, desde la matriz de rotacion del W3C: sin bloqueo
// de cardan cuando el celular esta casi vertical
addEventListener("deviceorientation", (e) => {
  if (e.alpha == null) return;
  const d = Math.PI / 180, cA = Math.cos(e.alpha * d), sA = Math.sin(e.alpha * d), cB = Math.cos(e.beta * d),
    sB = Math.sin(e.beta * d), cG = Math.cos(e.gamma * d), sG = Math.sin(e.gamma * d);
  const fx = -(cA * sG + sA * sB * cG), fy = -(sA * sG - cA * sB * cG), fz = -(cB * cG);
  orient = { rumbo: (Math.atan2(fx, fy) / d + 360) % 360, cabeceo: Math.asin(Math.max(-1, Math.min(1, -fz))) / d };
  pintarGuia();
});

function pintarGuia() {
  const hud = document.getElementById("hud");
  const conMeta = guia && (guia.tipo === "girar" || (guia.tipo === "primera" && guia.cabeceo != null));
  if (!conMeta || !orient) { hud.hidden = true; return; }
  hud.hidden = false;
  const giro = guia.tipo === "girar" ? ((guia.rumbo - orient.rumbo + 540) % 360) - 180 : 0;
  const baja = guia.cabeceo - orient.cabeceo;
  const listo = Math.abs(giro) < 5 && Math.abs(baja) < 6;
  hud.classList.toggle("listo", listo);
  document.getElementById("flecha").textContent = listo ? "●" : Math.abs(giro) >= 5 ? (giro > 0 ? "→" : "←") : (baja > 0 ? "↓" : "↑");
  document.getElementById("cuanto").textContent = listo ? "¡Saca la foto!"
    : Math.abs(giro) >= 5 ? `gira ${Math.abs(giro).toFixed(0)}° a la ${giro > 0 ? "derecha" : "izquierda"}`
    : `${baja > 0 ? "baja" : "sube"} ${Math.abs(baja).toFixed(0)}°`;
}

async function leerGuia() {
  while (true) {
    try { guia = await (await fetch("/api/guia", { cache: "no-store" })).json();
      document.getElementById("msg").textContent = guia.tipo === "girar" && orient
        ? `Foto ${guia.n_fotos + 1}: sigue la flecha girando el cuerpo en el mismo lugar, con el celular frente a ti. ` +
          "Cuando se ponga verde, saca la foto."
        : guia.mensaje;
      pintarGuia(); } catch (e) {}
    await dormir(700);
  }
}

async function iniciar() {
  let s;
  try {
    s = await navigator.mediaDevices.getUserMedia({ audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1440 } } });
  } catch (e) {
    estado(e.name === "NotAllowedError"
      ? "Chrome no tiene permiso de cámara: tócalo en el candado de la barra y permite la cámara."
      : "No pude abrir la cámara (" + e.name + ").");
    boton.disabled = true;
    return;
  }
  v.srcObject = s;
  await v.play();
  const pista = s.getVideoTracks()[0];
  if ("ImageCapture" in window) capturador = new ImageCapture(pista);
  else { boton.disabled = true; estado("Este Chrome no permite sacar fotos completas (sin ImageCapture)."); }
  try { await navigator.wakeLock?.request("screen"); } catch (e) {}
  enviar();
}

async function enviar() {   // ~8 cuadros/s achicados, solo para mirar en el PC
  const lienzo = document.createElement("canvas");
  while (true) {
    const t0 = performance.now();
    if (v.videoWidth) {
      const k = Math.min(1, 640 / Math.max(v.videoWidth, v.videoHeight));
      lienzo.width = Math.round(v.videoWidth * k);
      lienzo.height = Math.round(v.videoHeight * k);
      lienzo.getContext("2d").drawImage(v, 0, 0, lienzo.width, lienzo.height);
      const blob = await new Promise((r) => lienzo.toBlob(r, "image/jpeg", 0.6));
      const q = orient ? `?rumbo=${orient.rumbo.toFixed(1)}&cabeceo=${orient.cabeceo.toFixed(1)}` : "";
      try {
        await fetch("/api/cuadro" + q, { method: "POST", body: blob });
        if (enviados++ === 0) estado("Conectado con el PC");
      } catch (e) { estado("Sin conexión con el PC: reintentando…"); await dormir(1000); }
    }
    await dormir(Math.max(0, 125 - (performance.now() - t0)));
  }
}

boton.onclick = async () => {
  boton.disabled = true;
  const o = orient;   // la orientacion del momento en que tocaste el boton
  estado("Sacando foto…");
  try {
    let ajustes = {};
    try {
      const c = await capturador.getPhotoCapabilities();
      ajustes = { imageWidth: c.imageWidth.max, imageHeight: c.imageHeight.max };
    } catch (e) {}
    const foto = await capturador.takePhoto(ajustes);
    const q = `?sesion=${sesion}` + (o ? `&rumbo=${o.rumbo.toFixed(2)}&cabeceo=${o.cabeceo.toFixed(2)}` : "")
      + extraDepto();
    const r = await fetch("/api/foto" + q, { method: "POST", body: foto });
    if (!r.ok) throw new Error(await r.text());
    const j = await r.json();
    estado(`Foto guardada: ${j.ancho}×${j.alto}` + (j.fov_x ? ` · ${j.focal35} mm` : " · sin focal en el EXIF"));
  } catch (e) {
    estado("No se pudo sacar la foto: " + (e.message || e.name));
  }
  boton.disabled = false;
};
iniciar();
leerGuia();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
