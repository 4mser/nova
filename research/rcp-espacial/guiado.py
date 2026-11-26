"""Escaneo guiado v0: lo que pasa con cada foto que llega del puerto en vivo (en_vivo.py).

1. Al tiro, sin esperar a nada: el planificador dice la siguiente toma con el rumbo y la inclinacion que midio el
   celular al sacar la foto (girar en el lugar, con traslape). El celular la muestra con una flecha.
2. En segundo plano, una foto a la vez: el nucleo de la foto en el kernel privado de Kaggle, en CPU (MoGe-2 +
   Mask2Former), y estado_mundo en el PC. Su grilla del piso entra al mapa en vivo (mapa_vivo.py).
Nada se borra ni se sube fuera de ese kernel privado. La foto sale sin EXIF (correr.preparar_foto).
"""
import io
import json
import queue
import threading
import time
import traceback
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent
FOV_GRAN_ANGULAR = 89.9   # S26 FE en vertical, 13 mm equivalentes (EXIF de la foto del 25-11)
MAX_FOTO_KERNEL = 140_000  # bytes de JPEG; la gran angular del 25-11 da 118 KB a 1024 px
# Al girar en el lugar la camara no cambia de altura: una foto cuyo piso da otra altura encontro otro plano (un
# muro, una mesa) y su grilla caeria mal puesta. El 25-11 dos de cinco fotos dieron 1,01 y 0,00 m contra ~1,65 m.
TOLERANCIA_ALTURA = 0.25   # m respecto de la mediana de la ronda
ALTURA_VALIDA = (0.5, 2.3)


class Escaneo:
    def __init__(self, vivo, procesar=True):
        self.vivo = vivo
        self.tomas = []
        self.lock = threading.Lock()
        self.publicando = threading.Lock()   # una actualizacion a la vez: que una vieja no pise a una nueva
        self.cola = queue.Queue()
        self.actualizar()
        if procesar:
            threading.Thread(target=self.trabajador, daemon=True).start()

    # ------------------------------------------------------------ llegada de fotos

    def nueva_foto(self, info):
        toma = {k: info.get(k) for k in ("nombre", "rumbo", "cabeceo", "sesion", "fov_x", "focal35")}
        toma.update(ruta=str(self.vivo.carpeta / info["nombre"]), estado="en cola", grilla=None, nube=None,
                    error=None, resultado=None, inicio=None)
        with self.lock:
            self.tomas.append(toma)
        self.cola.put(toma)       # primero a la cola: si la guia falla, la foto igual se procesa
        self.actualizar()

    def retomar(self, resultados=None):
        """Vuelve a cargar la ultima ronda (la sesion de la foto mas nueva) desde el JSON al lado de cada foto.

        Las fotos que ya volvieron de Kaggle entran listas al mapa; las demas vuelven a la cola."""
        resultados = Path(resultados or RAIZ / "resultados")
        infos = []
        for lado in sorted(self.vivo.carpeta.glob("vivo_*.json")):
            try:
                infos.append(json.loads(lado.read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:
                print(f"[guiado] salto {lado.name}: {e!r}", flush=True)
        if not infos:
            return 0
        sesion = infos[-1].get("sesion")
        infos = [i for i in infos if i.get("sesion") == sesion]
        pendientes = []
        for info in infos:
            toma = {k: info.get(k) for k in ("nombre", "rumbo", "cabeceo", "sesion", "fov_x", "focal35")}
            toma.update(ruta=str(self.vivo.carpeta / info["nombre"]), estado="en cola", grilla=None, nube=None,
                        error=None, resultado=None, inicio=None)
            destino = resultados / Path(info["nombre"]).stem
            try:
                salida = json.loads((destino / "info.json").read_text())
                if salida.get("nombre") == destino.name and (destino / "visor_nube.bin").exists():
                    toma.update(estado="lista", grilla=grilla_de(destino), nube=nube_de(destino),
                                resultado=str(destino))
            except Exception as e:   # un archivo danado: esa foto se procesa de nuevo
                if (destino / "info.json").exists():
                    print(f"[guiado] no pude recargar {destino.name} ({e!r}): vuelve a la cola", flush=True)
            if toma["estado"] != "lista":
                pendientes.append(toma)
            with self.lock:
                self.tomas.append(toma)
        for toma in pendientes:
            self.cola.put(toma)
        self.actualizar()
        print(f"[guiado] retomada la ronda {sesion}: {len(infos)} fotos, {len(pendientes)} por procesar", flush=True)
        return len(infos)

    def actualizar(self):
        """Recalcula la guia y el mapa con lo que hay, y se los pasa al puerto."""
        with self.publicando:
            self._actualizar()

    def _actualizar(self):
        import mapa_vivo
        import planificador
        with self.lock:
            tomas = [dict(t) for t in self.tomas]
        con_rumbo = [t for t in tomas if t["rumbo"] is not None]
        avisos = []
        if len(con_rumbo) < len(tomas):
            avisos.append("una foto llego sin orientacion del celular: no entra al giro ni al mapa")
        if len({t["sesion"] for t in con_rumbo}) > 1:
            avisos.append("la pagina del celular se recargo a mitad del escaneo: el giroscopio volvio a cero y los "
                          "giros dejan de calzar; conviene partir de nuevo")
        if len({t["focal35"] for t in tomas if t["focal35"]}) > 1:
            avisos.append("hay fotos de lentes distintos (revisa que la camara no cambie a otro lente)")
        fov = next((t["fov_x"] for t in con_rumbo if t["fov_x"]), FOV_GRAN_ANGULAR)
        guia = planificador.siguiente([t["rumbo"] for t in con_rumbo], [t["cabeceo"] for t in con_rumbo], fov)
        if con_rumbo and "rumbo" in guia:
            guia["rumbo_mapa"] = float((guia["rumbo"] - con_rumbo[0]["rumbo"] + 180) % 360 - 180)
        dudosas = pisos_dudosos(con_rumbo)
        for t in con_rumbo:
            if t["nombre"] in dudosas:
                t["estado"] = "lista, fuera del mapa"
                avisos.append(f"{t['nombre']}: {dudosas[t['nombre']]}")
        guia.update(n_fotos=len(tomas), fov_x=fov, avisos=avisos,
                    tomas=[{"nombre": t["nombre"], "estado": t["estado"], "error": t["error"], "inicio": t["inicio"]}
                           for t in tomas])
        en_mapa = [{"rumbo": t["rumbo"], "grilla": None if t["nombre"] in dudosas else t["grilla"],
                    "nube": None if t["nombre"] in dudosas else t["nube"]} for t in con_rumbo]
        mapa = mapa_vivo.fusionar([{"rumbo": t["rumbo"], "grilla": t["grilla"]} for t in en_mapa])
        nube = mapa_vivo.unir_nubes([{"rumbo": t["rumbo"], "nube": t["nube"]} for t in en_mapa])
        # la nube solo crece cuando vuelve una foto: su version es cuantas fotos trae
        mapa["nube"] = {"n": nube["n"] if nube else 0,
                        "version": sum(t["nube"] is not None for t in en_mapa)}
        self.vivo.publicar(guia, mapa, nube["bytes"] if nube else None)

    # ------------------------------------------------------------ procesamiento

    def trabajador(self):
        while True:
            toma = self.cola.get()
            try:
                self.marcar(toma, estado="procesando en Kaggle", inicio=time.time())
                destino = procesar_en_kaggle(Path(toma["ruta"]))
                self.marcar(toma, estado="lista", grilla=grilla_de(destino), nube=nube_de(destino),
                            resultado=str(destino))
            except Exception as e:  # una foto fallida no detiene el escaneo
                traceback.print_exc()
                self.marcar(toma, estado="error", error=str(e)[:300])

    def marcar(self, toma, **cambios):
        with self.lock:
            toma.update(cambios)
        print(f"[guiado] {toma['nombre']}: {toma['estado']}" + (f" ({toma['error']})" if toma["error"] else ""),
              flush=True)
        try:
            self.actualizar()
        except Exception:   # que una guia o un mapa que fallan no maten el hilo que procesa las fotos
            traceback.print_exc()


def pisos_dudosos(tomas):
    """{nombre: motivo} de las fotos procesadas cuyo piso no calza con el resto de la ronda (ver TOLERANCIA_ALTURA)."""
    con_piso = [t for t in tomas if t.get("grilla") is not None and t["grilla"].get("altura_camara") is not None]
    if not con_piso:
        return {}
    alturas = [t["grilla"]["altura_camara"] for t in con_piso]
    etiquetadas = [h for t, h in zip(con_piso, alturas) if t["grilla"].get("metodo_piso") == "etiquetas de piso"
                   and ALTURA_VALIDA[0] <= h <= ALTURA_VALIDA[1]]
    validas = [h for h in alturas if ALTURA_VALIDA[0] <= h <= ALTURA_VALIDA[1]]
    ref = float(np.median(etiquetadas or validas)) if (etiquetadas or validas) else None
    dudosas = {}
    for t, h in zip(con_piso, alturas):
        if not ALTURA_VALIDA[0] <= h <= ALTURA_VALIDA[1]:
            dudosas[t["nombre"]] = f"el piso dio la camara a {h:.2f} m del suelo: no se encontro el piso, queda fuera del mapa"
        elif ref is not None and abs(h - ref) > TOLERANCIA_ALTURA:
            dudosas[t["nombre"]] = (f"el piso dio {h:.2f} m de altura contra {ref:.2f} m de las demas fotos: encontro "
                                    "otro plano (muro o mesa), queda fuera del mapa")
    return dudosas


def procesar_en_kaggle(ruta, intentos=3):
    """La foto por el mismo camino que correr.py, pero en CPU (la cola de GPU se trabo >90 min el 23-11)."""
    import correr
    import estado_mundo
    nombre = ruta.stem
    foto, fov, _ = correr.preparar_foto(ruta, nombre)
    if len(foto) > MAX_FOTO_KERNEL:   # va en base64 dentro del script: Kaggle acepto 231 KB y rechazo 1,2 MB
        from PIL import Image
        buf = io.BytesIO()
        Image.open(io.BytesIO(foto)).save(buf, "JPEG", quality=80)
        foto = buf.getvalue()
    d = correr.generar_kernel(foto, fov, nombre)
    meta_ruta = d / "kernel-metadata.json"
    meta = json.loads(meta_ruta.read_text(encoding="utf-8"))
    meta["enable_gpu"] = False
    meta_ruta.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    r = _kaggle("kernels", "push", "-p", str(d))   # sin --accelerator: CPU
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        raise RuntimeError("no se pudo subir el kernel: " + (r.stdout + r.stderr).strip()[-200:])
    esperar_arranque()   # que el estado que se mire sea el de esta corrida, no el COMPLETE de la anterior
    for k in range(intentos):
        ok = correr.esperar(max_min=30)
        destino = correr.bajar(nombre)
        info = destino / "info.json"
        nombre_salida = json.loads(info.read_text()).get("nombre") if info.exists() else None
        if ok and (destino / "mapas.npz").exists() and nombre_salida == nombre:
            estado_mundo.procesar(destino)
            return destino
        if nombre_salida != nombre:   # bajo la salida de otra foto: no dejarla con el nombre de esta
            import shutil
            shutil.rmtree(destino, ignore_errors=True)
            if ok:
                time.sleep(30 * (k + 1))
                continue
            raise RuntimeError("Kaggle no termino la corrida de esta foto (fallo o se acabaron los 30 min)")
        correr.mostrar_log(destino)
        raise RuntimeError("el kernel fallo; el log quedo en " + str(destino))
    raise RuntimeError("Kaggle siguio entregando la salida de otra foto")


def _kaggle(*args, timeout=300):
    """El CLI de Kaggle con tiempo limite: si la red lo cuelga, la foto falla en vez de quedar 'procesando'."""
    import os
    import subprocess
    import sys
    return subprocess.run([sys.executable, "-m", "kaggle.cli", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                          timeout=timeout)


def esperar_arranque(max_s=240):
    """Tras el push, espera a que Kaggle muestre la corrida nueva (en cola o corriendo)."""
    import correr
    t0 = time.time()
    while time.time() - t0 < max_s:
        try:
            r = _kaggle("kernels", "status", f"{correr.USUARIO}/{correr.SLUG}", timeout=60)
            estado = (r.stdout + r.stderr).lower()
        except Exception:
            estado = ""
        if "queued" in estado or "running" in estado:
            return True
        time.sleep(10)
    return False


def grilla_de(destino):
    """La grilla del piso que arma el nucleo (libre, ocupado, peligro), sin la nube, para no llenar la memoria."""
    import estado_mundo
    m = dict(np.load(destino / "mapas.npz", allow_pickle=False))
    info_ruta = destino / "info.json"
    info = json.loads(info_ruta.read_text()) if info_ruta.exists() else {}
    estado, extras = estado_mundo.construir_estado(m, info)
    g = extras["grilla"]
    return {"x0": float(g.x0), "y0": float(g.y0), "nx": int(g.nx), "ny": int(g.ny), "libre": extras["libre"],
            "ocupado": extras["ocupado"], "peligro": extras["peligro"],
            "altura_camara": estado["marco"]["altura_camara_m"], "metodo_piso": estado["marco"]["metodo_piso"]}


PUNTOS_POR_FOTO = 80_000


def nube_de(destino, maximo=PUNTOS_POR_FOTO):
    """La nube 3D de la foto (la que exporta estado_mundo para el visor), en el marco de su piso y raleada."""
    meta = json.loads((destino / "visor.json").read_text(encoding="utf-8"))
    n = meta["n"]
    buf = (destino / "visor_nube.bin").read_bytes()
    xyz = np.frombuffer(buf, np.float32, n * 3).reshape(n, 3)
    rgb = np.frombuffer(buf, np.uint8, n * 3, offset=n * 12).reshape(n, 3)
    if n > maximo:
        idx = np.sort(np.random.default_rng(0).choice(n, maximo, replace=False))
        xyz, rgb = xyz[idx], rgb[idx]
    return {"xyz": np.array(xyz), "rgb": np.array(rgb)}
