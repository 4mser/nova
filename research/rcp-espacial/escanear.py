"""Escaneo 3D: video del telefono -> nube de puntos en metros -> estado del mundo con zonas de RCP.

    python escanear.py                          # trae por cable el ultimo video del telefono y hace todo
    python escanear.py --video ruta/video.mp4   # usa un video que ya esta en el PC
    python escanear.py --fotos carpeta/         # usa fotos sueltas en vez de video
    python escanear.py --solo-local resultados/escaneo_X   # recalcula en el PC sin volver a Kaggle

Los cuadros (1024 px, sin metadatos) se suben a un dataset PRIVADO de Kaggle; las redes corren en un kernel
privado con GPU T4. La nube se procesa en el PC.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
import correr  # noqa: E402

USUARIO = correr.USUARIO
SLUG = "rcp-espacial-escaneo"
DATASET = f"{USUARIO}/rcp-espacial-escaneo-cuadros"
N_CUADROS = 40
LADO = 1024


def traer_video():
    destino = RAIZ / "videos"
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(RAIZ / "traer_del_telefono.ps1"), "-Destino", str(destino), "-Tipo", "video"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("no pude traer el video del telefono:\n" + (r.stderr or r.stdout)[-800:])
    rutas = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    return Path(rutas[-1])


def achicar(img_bgr):
    import cv2
    h, w = img_bgr.shape[:2]
    f = LADO / max(h, w)
    return cv2.resize(img_bgr, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA) if f < 1 else img_bgr


def cuadros_de_video(video, carpeta, n=N_CUADROS):
    """Divide el video en n tramos y de cada tramo guarda el cuadro mas nitido (varianza del laplaciano)."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        sys.exit("OpenCV no pudo leer el video (formato no soportado?)")
    bordes = np.linspace(0, total, n + 1)
    mejores = [(-1.0, None)] * n
    paso = 1 if total <= 4 * n else 2  # en videos cortos hay que mirar todos los cuadros
    i = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i % paso == 0:
            b = min(int(np.searchsorted(bordes, i, side="right")) - 1, n - 1)
            g = cv2.cvtColor(cv2.resize(fr, None, fx=0.25, fy=0.25), cv2.COLOR_BGR2GRAY)
            nitidez = cv2.Laplacian(g, cv2.CV_64F).var()
            if nitidez > mejores[b][0]:
                mejores[b] = (nitidez, achicar(fr))
        i += 1
    cap.release()
    carpeta.mkdir(parents=True, exist_ok=True)
    k = 0
    for nit, fr in mejores:
        if fr is not None:
            cv2.imwrite(str(carpeta / f"cuadro_{k:03d}.jpg"), fr, [cv2.IMWRITE_JPEG_QUALITY, 92])
            k += 1
    print(f"{k} cuadros de {i} ({video.name}); nitidez minima {min(m[0] for m in mejores if m[1] is not None):.0f}")
    return k


def cuadros_de_fotos(fotos, carpeta):
    from PIL import Image, ImageOps
    carpeta.mkdir(parents=True, exist_ok=True)
    rutas = sorted(p for p in Path(fotos).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    for k, p in enumerate(rutas):
        img = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        img.thumbnail((LADO, LADO), Image.LANCZOS)
        img.save(carpeta / f"cuadro_{k:03d}.jpg", quality=92)
    return len(rutas)


def subir_dataset(cuadros, nombre):
    d = RAIZ / "trabajo" / "dataset_escaneo"
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(cuadros, d)
    (d / "dataset-metadata.json").write_text(json.dumps(
        {"title": "rcp-espacial-escaneo-cuadros", "id": DATASET, "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
    st = correr.kaggle("datasets", "status", DATASET, check=False)
    existe = st.returncode == 0 and "ready" in (st.stdout + st.stderr).lower()
    if existe:
        r = correr.kaggle("datasets", "version", "-p", str(d), "-m", f"escaneo {nombre}", "-r", "skip", check=False)
    else:
        r = correr.kaggle("datasets", "create", "-p", str(d), "-r", "skip", check=False)
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode != 0:
        sys.exit("no se pudo subir el dataset")
    t0 = time.time()
    time.sleep(10)
    while time.time() - t0 < 300:
        s = (correr.kaggle("datasets", "status", DATASET, check=False).stdout or "").lower()
        if "ready" in s:
            print(f"dataset listo en {time.time() - t0:.0f} s")
            return
        time.sleep(10)
    sys.exit("el dataset no quedo listo en 5 min")


def generar_kernel(nombre):
    import re
    codigo = (RAIZ / "kaggle_escaneo.py").read_text(encoding="utf-8")
    codigo = re.sub(r"^NOMBRE = .*$", f"NOMBRE = {nombre!r}", codigo, count=1, flags=re.M)
    d = RAIZ / "trabajo" / "kernel_escaneo"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kaggle_escaneo.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{USUARIO}/{SLUG}", title=SLUG, code_file="kaggle_escaneo.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[DATASET], competition_sources=[], kernel_sources=[], model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return d


def local(destino, abrir=True):
    import nube_estado
    html = nube_estado.procesar_nube(destino)
    print("resultado:", html)
    if abrir and os.name == "nt":
        os.startfile(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video")
    ap.add_argument("--fotos")
    ap.add_argument("--solo-local", metavar="CARPETA")
    ap.add_argument("--cuadros", type=int, default=N_CUADROS)
    ap.add_argument("--sin-abrir", action="store_true")
    a = ap.parse_args()
    if a.solo_local:
        local(Path(a.solo_local).resolve(), not a.sin_abrir)
        return
    if a.fotos:
        nombre = "escaneo_" + Path(a.fotos).name
    else:
        video = Path(a.video) if a.video else traer_video()
        nombre = "escaneo_" + video.stem
    cuadros = RAIZ / "trabajo" / nombre / "cuadros"
    shutil.rmtree(cuadros, ignore_errors=True)
    k = cuadros_de_fotos(a.fotos, cuadros) if a.fotos else cuadros_de_video(video, cuadros, a.cuadros)
    if k < 3:
        sys.exit("hacen falta al menos 3 cuadros")
    subir_dataset(cuadros, nombre)
    correr.subir(generar_kernel(nombre))
    ok = correr.esperar(max_min=40, slug=SLUG)
    destino = correr.bajar(nombre, slug=SLUG)
    if not ok or not (destino / "nube.npz").exists():
        correr.mostrar_log(destino)
        sys.exit("el kernel fallo; arriba esta el final del log")
    local(destino, not a.sin_abrir)


if __name__ == "__main__":
    main()
