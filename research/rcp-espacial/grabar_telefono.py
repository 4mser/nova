"""Vincula el telefono por wifi con un QR, graba un video con su camara y arma el escaneo 3D.

    python grabar_telefono.py --qr                 # muestra un QR; el telefono lo escanea y empieza todo
    python grabar_telefono.py                      # si ya esta vinculado y conectado
    python grabar_telefono.py --segundos 40 --trasera --sin-escanear

En el telefono: Opciones de desarrollador > Depuracion inalambrica > Vincular dispositivo con codigo QR.
El PC avisa en voz alta cuando empieza y cuando termina de grabar.
"""
import argparse
import re
import secrets
import string
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
import foto_telefono as ft  # noqa: E402

CARPETA = ft.CARPETA


def decir(texto):
    print(">>", texto, flush=True)
    import correr
    correr.avisar(texto)
    subprocess.Popen(["powershell", "-NoProfile", "-Command",
                      "Add-Type -AssemblyName System.Speech; "
                      f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{texto}')"])


def pagina_qr(nombre, clave):
    texto = f"WIFI:T:ADB;S:{nombre};P:{clave};;"
    html = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Vincular telefono</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f8fafc;color:#0f172a;
font:18px/1.5 system-ui,sans-serif;text-align:center}}#qr{{padding:24px;background:#fff;border-radius:16px;
display:inline-block;margin:16px}}</style></head><body><div>
<h1>Escanea con el telefono</h1>
<p>Opciones de desarrollador &rarr; Depuracion inalambrica &rarr; <b>Vincular dispositivo con codigo QR</b></p>
<div id="qr"></div><p>Al vincular, el PC avisa en voz alta y empieza a grabar.</p></div>
<script>new QRCode(document.getElementById("qr"),{{text:{texto!r},width:320,height:320}});</script>
</body></html>"""
    ruta = RAIZ / "trabajo" / "vincular_qr.html"
    ruta.parent.mkdir(exist_ok=True)
    ruta.write_text(html, encoding="utf-8")
    webbrowser.open(ruta.as_uri())


def vincular_qr(espera_min=15):
    nombre = "rcp-" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    clave = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))
    pagina_qr(nombre, clave)
    print("QR abierto en el navegador; esperando que el telefono lo escanee...", flush=True)
    t0 = time.time()
    while time.time() - t0 < espera_min * 60:
        r = ft.adb("mdns", "services", check=False)
        m = re.search(rf"^{re.escape(nombre)}\s+_adb-tls-pairing\._tcp\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)", r.stdout, re.M)
        if m:
            r = ft.adb("pair", m.group(1), clave, check=False)
            print((r.stdout + r.stderr).strip(), flush=True)
            if "Successfully paired" in r.stdout:
                ft.conectar(m.group(1).split(":")[0])
                return
        time.sleep(2)
    sys.exit("el telefono no escaneo el QR a tiempo")


def listado():
    return set(ft.adb("shell", f"ls -a {CARPETA}").stdout.split())


def grabar(segundos, frontal=True):
    lado = "1" if frontal else "0"
    antes = listado()
    ft.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    ft.adb("shell", "am", "start", "-a", "android.media.action.VIDEO_CAMERA",
           "--ei", "android.intent.extras.CAMERA_FACING", lado,
           "--ei", "android.intent.extras.LENS_FACING_FRONT", lado,
           "--ez", "android.intent.extra.USE_FRONT_CAMERA", "true" if frontal else "false")
    decir("Empiezo a grabar en cinco segundos")
    time.sleep(5)
    # Samsung: la tecla de volumen graba. Una sola pulsacion: otra tecla podria detener la grabacion.
    ft.adb("shell", "input", "keyevent", "KEYCODE_VOLUME_UP")
    time.sleep(2.5)
    if listado() - antes:
        decir(f"Grabando. Camina despacio por la pieza durante {segundos} segundos")
    else:
        decir(f"Revisa la pantalla: deberia estar grabando. Sigo {segundos} segundos")
    captura = subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout
    (RAIZ / "trabajo" / "captura_grabando.png").write_bytes(captura)
    time.sleep(segundos)
    ft.adb("shell", "input", "keyevent", "KEYCODE_VOLUME_UP")
    decir("Listo, ya puedes parar")
    time.sleep(3)
    nuevos = [n for n in listado() - antes if n.lower().endswith((".mp4", ".mov")) and not n.startswith(".")]
    t0 = time.time()
    while not nuevos and time.time() - t0 < 30:
        time.sleep(1)
        nuevos = [n for n in listado() - antes if n.lower().endswith((".mp4", ".mov")) and not n.startswith(".")]
    if not nuevos:
        sys.exit("no encontre el video nuevo en DCIM/Camera")
    nombre = sorted(nuevos)[-1]
    previo = -1
    while ft.tamano(nombre) != previo:
        previo = ft.tamano(nombre)
        time.sleep(1)
    destino = RAIZ / "videos"
    destino.mkdir(exist_ok=True)
    print("bajando", nombre, f"({previo / 1e6:.0f} MB) por wifi...", flush=True)
    ft.adb("pull", f"{CARPETA}/{nombre}", str(destino / nombre))
    return destino / nombre


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qr", action="store_true")
    ap.add_argument("--segundos", type=int, default=30)
    ap.add_argument("--trasera", action="store_true")
    ap.add_argument("--sin-escanear", action="store_true")
    a = ap.parse_args()
    if a.qr and not ft.dispositivos():
        vincular_qr()
    else:
        ft.conectar()
    print("conectado:", ft.dispositivos(), flush=True)
    video = grabar(a.segundos, frontal=not a.trasera)
    print("video:", video, flush=True)
    if not a.sin_escanear:
        decir("Armando el escaneo en Kaggle")
        subprocess.run([sys.executable, "-u", str(RAIZ / "escanear.py"), "--video", str(video)], check=False)


if __name__ == "__main__":
    main()
