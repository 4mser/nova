"""Saca una foto con la camara del telefono por adb (wifi o cable), la trae al PC y opcionalmente la procesa.

    python foto_telefono.py --vincular 123456            # primera vez: vincula por wifi (busca el telefono por mDNS)
    python foto_telefono.py --vincular 123456 --ip 192.168.1.50:37123   # si mDNS no lo encuentra
    python foto_telefono.py                              # camara frontal -> fotos/
    python foto_telefono.py --trasera --procesar         # camara trasera y luego correr.py

El telefono tiene que estar desbloqueado. Samsung usa las teclas de volumen como obturador.
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
CARPETA = "/sdcard/DCIM/Camera"


def adb(*a, check=True):
    r = subprocess.run(["adb", *a], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"adb {' '.join(a)} fallo: {(r.stderr or r.stdout).strip()}")
    return r


def servicios_mdns(tipo, espera=30):
    """IP:puerto de los servicios adb anunciados por mDNS (_adb-tls-pairing o _adb-tls-connect)."""
    t0 = time.time()
    while time.time() - t0 < espera:
        r = adb("mdns", "services", check=False)
        hallados = re.findall(rf"{tipo}\._tcp\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)", r.stdout)
        if hallados:
            return hallados
        time.sleep(2)
    return []


def vincular(codigo, ip=None):
    destino = ip or next(iter(servicios_mdns("_adb-tls-pairing")), None)
    if not destino:
        sys.exit("no encontre el telefono por mDNS: pasa --ip con la IP:puerto de la ventana de vinculacion")
    print("vinculando con", destino)
    r = adb("pair", destino, codigo, check=False)
    print((r.stdout + r.stderr).strip())
    if "Successfully paired" not in r.stdout:
        sys.exit("no se pudo vincular")
    conectar(destino.split(":")[0])


def fijar_serial():
    """adb puede ver el mismo telefono dos veces (IP:puerto y nombre mDNS): se fija uno para todos los comandos."""
    ds = dispositivos()
    if ds:
        por_ip = [d for d in ds if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", d)]
        os.environ["ANDROID_SERIAL"] = (por_ip or ds)[0]
    return ds


def conectar(ip_sola=None):
    if fijar_serial():
        return
    for destino in servicios_mdns("_adb-tls-connect", espera=20):
        if ip_sola is None or destino.startswith(ip_sola + ":"):
            r = adb("connect", destino, check=False)
            print((r.stdout + r.stderr).strip())
            if fijar_serial():
                return
    sys.exit("no pude conectar: en Depuracion inalambrica copia la IP:puerto y corre  adb connect IP:PUERTO")


def dispositivos():
    r = adb("devices", check=False)
    return [l.split()[0] for l in r.stdout.splitlines()[1:] if l.strip().endswith("device")]


def ultimo():
    return adb("shell", f"ls -t {CARPETA} | head -1").stdout.strip()


def tamano(nombre):
    r = adb("shell", f"stat -c %s {CARPETA}/{nombre}", check=False)
    return int(r.stdout.strip() or 0)


def sacar_foto(frontal=True, espera=3.0):
    antes = ultimo()
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    lado = "1" if frontal else "0"
    adb("shell", "am", "start", "-a", "android.media.action.STILL_IMAGE_CAMERA",
        "--ei", "android.intent.extras.CAMERA_FACING", lado,
        "--ei", "android.intent.extras.LENS_FACING_FRONT", lado,
        "--ez", "android.intent.extra.USE_FRONT_CAMERA", "true" if frontal else "false")
    time.sleep(espera)
    for tecla in ("KEYCODE_CAMERA", "KEYCODE_VOLUME_UP"):
        adb("shell", "input", "keyevent", tecla)
        for _ in range(20):
            time.sleep(0.5)
            nuevo = ultimo()
            if nuevo and nuevo != antes:
                previo = -1
                while tamano(nuevo) != previo:  # esperar a que termine de escribirse
                    previo = tamano(nuevo)
                    time.sleep(0.7)
                return nuevo
    sys.exit("no aparecio una foto nueva: revisa que el telefono este desbloqueado y la camara abierta")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vincular", metavar="CODIGO")
    ap.add_argument("--ip", help="IP:puerto de la ventana de vinculacion, si mDNS no lo encuentra")
    ap.add_argument("--trasera", action="store_true")
    ap.add_argument("--procesar", action="store_true", help="correr el estado del mundo sobre la foto")
    a = ap.parse_args()
    if a.vincular:
        vincular(a.vincular, a.ip)
    else:
        conectar()
    print("conectado:", dispositivos())
    nombre = sacar_foto(frontal=not a.trasera)
    destino = RAIZ / "fotos"
    destino.mkdir(exist_ok=True)
    adb("pull", f"{CARPETA}/{nombre}", str(destino / nombre))
    print("foto:", destino / nombre)
    if a.procesar:
        subprocess.run([sys.executable, str(RAIZ / "correr.py"), str(destino / nombre)], check=False)


if __name__ == "__main__":
    main()
