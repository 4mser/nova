"""Escaneo 3D: video del telefono -> nube de puntos en metros -> estado del mundo con zonas de RCP.

    python escanear.py                          # baja por wifi (adb) el ultimo video del telefono y hace todo
    python escanear.py --video ruta/video.mp4   # usa un video que ya esta en el PC
    python escanear.py --fotos carpeta/         # usa fotos sueltas en vez de video
    python escanear.py --solo-local resultados/escaneo_X   # recalcula en el PC sin volver a la GPU
    python escanear.py --kaggle ...             # version 1: 40 cuadros por tiempo en una T4 de Kaggle

Version 2 (por defecto): cuadros clave por movimiento (flujo optico en el PC, sin redes) y reconstruccion en
Modal (modal_escaneo.py, GPU H100/A100) con filtro de consistencia entre vistas. La nube se procesa en el PC.
"""
import math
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


def elegir_clave(grises, nitidez, umbral=0.06, ventana=6, frac_nitidez=0.4, sin_textura_cada=15, separacion=4):
    """Indices de cuadros clave: uno nuevo cada vez que la camara se movio lo suficiente.

    El movimiento es la mediana del desplazamiento de puntos seguidos con flujo optico (Lucas-Kanade)
    desde el ultimo cuadro clave, como fraccion de la diagonal; tambien dispara si se pierde la mitad de
    los puntos (la vista cambio mucho). Entre los candidatos cercanos se elige el mas nitido, y se evitan
    los movidos (nitidez < frac_nitidez * mediana del video). Quedarse quieto no agrega cuadros.
    En paredes lisas, sin puntos que seguir, se cae a un cuadro cada `sin_textura_cada`.
    """
    import cv2
    n = len(grises)
    if n == 0:
        return []
    nitidez = np.asarray(nitidez, float)
    diag = math.hypot(*grises[0].shape)
    minimo = frac_nitidez * float(np.median(nitidez))

    def iniciar(i):
        p = cv2.goodFeaturesToTrack(grises[i], 300, 0.01, 7)
        p = p if p is not None else np.empty((0, 1, 2), np.float32)
        return p, p.copy(), np.ones(len(p), bool), i

    primero = int(np.argmax(nitidez[:ventana + 1]))
    claves = [primero]
    ref, cur, vivos, desde = iniciar(primero)
    mov = np.zeros(n)          # movimiento de cada cuadro respecto del ultimo cuadro clave (fraccion de umbral)
    pendiente = None
    for t in range(primero + 1, n):
        if vivos.any():
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(grises[t - 1], grises[t], cur, None, winSize=(21, 21), maxLevel=3)
            vivos &= st.ravel().astype(bool)
            cur = nxt
        if len(ref) < 20:
            mov[t] = (t - desde) / sin_textura_cada
        elif vivos.sum() < 0.5 * len(ref):
            mov[t] = np.inf
        else:
            desp = np.linalg.norm((cur - ref).reshape(-1, 2)[vivos], axis=1)
            mov[t] = float(np.median(desp)) / diag / umbral
        if pendiente is None and mov[t] >= 1:
            pendiente = max(t, claves[-1] + separacion)   # en un paneo rapido no entra un cuadro por cada cuadro
        if pendiente is not None and t >= pendiente:
            # candidatos: despues del ultimo cuadro clave y ya con el 60 % del movimiento (si no, repiten la vista)
            a = max(claves[-1] + separacion, pendiente - ventana, desde + 1)
            cand = [k for k in range(a, t + 1) if nitidez[k] >= minimo and mov[k] >= 0.6]
            if cand or t - pendiente >= 2 * ventana:
                k = max(cand, key=lambda k: nitidez[k]) if cand else a + int(np.argmax(nitidez[a:t + 1]))
                claves.append(k)
                ref, cur, vivos, desde = iniciar(t)
                pendiente = None
    return claves


def leer_grises(video, lado_gris=320, lado_nitidez=480):
    """Primera pasada: gris chico de cada cuadro (para el flujo optico) y su nitidez."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    grises, nitidez = [], []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        h, w = fr.shape[:2]
        g = cv2.cvtColor(cv2.resize(fr, None, fx=lado_nitidez / max(h, w), fy=lado_nitidez / max(h, w),
                                    interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        nitidez.append(cv2.Laplacian(g, cv2.CV_64F).var())
        grises.append(cv2.resize(g, None, fx=lado_gris / lado_nitidez, fy=lado_gris / lado_nitidez,
                                 interpolation=cv2.INTER_AREA))
    cap.release()
    if not grises:
        sys.exit("OpenCV no pudo leer el video (formato no soportado?)")
    return grises, np.array(nitidez)


def cuadros_clave(video, carpeta, max_cuadros=120, min_cuadros=30):
    """Cuadros clave por movimiento; ajusta el umbral hasta quedar entre min_cuadros y max_cuadros.
    El umbral no baja de 0,03: mas abajo, el pulso de la mano estando quieto ya dispara cuadros."""
    import cv2
    grises, nitidez = leer_grises(video)
    umbral = 0.06
    claves = elegir_clave(grises, nitidez, umbral)
    for _ in range(12):
        if len(claves) > max_cuadros:
            umbral *= 1.25
        elif len(claves) < min_cuadros and umbral > 0.03:
            umbral *= 0.75
        else:
            break
        claves = elegir_clave(grises, nitidez, umbral)
    claves = set(claves)
    carpeta.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video))
    i = k = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i in claves:
            cv2.imwrite(str(carpeta / f"cuadro_{k:03d}.jpg"), achicar(fr), [cv2.IMWRITE_JPEG_QUALITY, 92])
            k += 1
        i += 1
    cap.release()
    nit = nitidez[sorted(claves)]
    print(f"{k} cuadros clave de {len(grises)} ({video.name}); umbral de movimiento {umbral:.3f}; "
          f"nitidez minima {nit.min():.0f} (mediana del video {np.median(nitidez):.0f})")
    return k


def traer_video_wifi():
    """Baja por adb (wifi) el video mas reciente de DCIM/Camera."""
    import foto_telefono as ft
    ft.conectar()
    nombres = ft.adb("shell", f"ls -t {ft.CARPETA}").stdout.split()
    videos = [n for n in nombres if n.lower().endswith((".mp4", ".mov")) and not n.startswith(".")]
    if not videos:
        sys.exit("no hay videos en DCIM/Camera del telefono")
    destino = RAIZ / "videos" / videos[0]
    destino.parent.mkdir(exist_ok=True)
    if not destino.exists() or destino.stat().st_size != ft.tamano(videos[0]):
        print("bajando", videos[0], f"({ft.tamano(videos[0]) / 1e6:.0f} MB) por wifi...", flush=True)
        ft.adb("pull", f"{ft.CARPETA}/{videos[0]}", str(destino))
    return destino


def reconstruir_modal(cuadros, nombre):
    import modal_escaneo
    jpgs = [p.read_bytes() for p in sorted(cuadros.glob("cuadro_*.jpg"))]
    t0 = time.time()
    res = modal_escaneo.reconstruir_remoto(jpgs, nombre)
    destino = RAIZ / "resultados" / nombre
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "nube.npz").write_bytes(res["npz"])
    res["info"]["segundos_total"] = round(time.time() - t0, 1)
    (destino / "info.json").write_text(json.dumps(res["info"], indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: res["info"].get(k) for k in ("cuadros", "puntos", "escala", "dispersion_escala",
                                                       "consistencia", "gpu", "segundos", "segundos_total")},
                     ensure_ascii=False))
    return destino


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


SLUG_V2 = "rcp-espacial-escaneo-v2"
MAX_KAGGLE = 60   # cuadros clave que caben en la T4 de 16 GB
MAIN_KAGGLE_V2 = '''

# ---- arranque del kernel (lo agrega escanear.py) ----
NOMBRE_ESCANEO = @@NOMBRE@@
GEOMETRIA = @@GEOMETRIA@@
DA3_COMMIT_GSPLAT = "0b4dddf04cb687367602c01196913cde6a743d70"


def _sh(cmd, check=True):
    import subprocess
    print("$", cmd, flush=True)
    return subprocess.run(cmd, shell=True, check=check)


def _preparar_vggt():
    import os
    import sys
    repos = [("https://github.com/facebookresearch/vggt.git", "a288dd0f14786c93483e45524328726ab7b1b4ce", "/tmp/vggt"),
             ("https://github.com/microsoft/MoGe.git", "b942f00bdc2a2a23ebb474fbe034d487e6dcceec", "/tmp/MoGe")]
    for repo, commit, destino in repos:
        if not os.path.exists(destino):
            _sh(f"git clone -q {repo} {destino} && git -C {destino} checkout -q {commit}")
        sys.path.insert(0, destino)
    _sh("pip install -q --no-deps 'git+https://github.com/EasternJournalist/utils3d.git@"
        "3fab839f0be9931dac7c8488eb0e1600c236e183'")


def _preparar_da3():
    """Depth Anything 3 sin tocar el torch/numpy de Kaggle; xformers es opcional en su codigo."""
    import math
    import os
    import sys
    if not os.path.exists("/tmp/da3"):
        _sh("git clone -q https://github.com/ByteDance-Seed/Depth-Anything-3 /tmp/da3")
    _sh("git -C /tmp/da3 log -1 --format=%H")
    _sh("pip freeze | grep -iE '^(torch|torchvision|numpy)==' > /tmp/fijos.txt; cat /tmp/fijos.txt")
    for p in ["addict", "einops", "huggingface_hub", "safetensors", "omegaconf", "trimesh", "imageio", "plyfile", "e3nn",
              "pillow_heif", "typer", "moviepy==1.0.3", "evo", "open3d", "pycolmap"]:
        _sh(f"pip install -q -c /tmp/fijos.txt '{p}'", check=False)
    _sh("pip install -q --no-deps --ignore-requires-python -e /tmp/da3", check=False)   # pide python<=3.13
    sys.path.insert(0, "/tmp/da3/src")
    sys.modules.setdefault("numpy.math", math)   # numpy 2 ya no trae numpy.math


def _main_kaggle():
    import glob
    import traceback
    from PIL import Image
    if GEOMETRIA == "da3":
        _preparar_da3()
    else:
        _preparar_vggt()
    rutas = sorted(glob.glob("/kaggle/input/**/cuadro_*.jpg", recursive=True))
    imgs = [Image.open(r).convert("RGB") for r in rutas]
    npz, info = reconstruir_cuadros(imgs, NOMBRE_ESCANEO, geometria=GEOMETRIA)
    open("/kaggle/working/nube.npz", "wb").write(npz)
    json.dump(info, open("/kaggle/working/info.json", "w"), indent=1)
    if GEOMETRIA == "da3":   # gaussian splatting: opcional, la nube ya quedo guardada
        try:
            _sh(f"BUILD_NO_CUDA=1 pip install -q --no-build-isolation "
                f"'git+https://github.com/nerfstudio-project/gsplat.git@{DA3_COMMIT_GSPLAT}'")
            usados = gaussianas_da3(imgs, "/kaggle/working/gs")
            info["gaussianas"] = {"cuadros": len(usados)}
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            info["errores"].append(f"gaussianas: {e!r}")
        json.dump(info, open("/kaggle/working/info.json", "w"), indent=1)


_main_kaggle()
'''
SLUG_DA3 = "rcp-espacial-escaneo-da3"


def generar_kernel_v2(nombre, geometria="vggt", carpeta=None):
    """carpeta: donde se escribe el kernel (los tests pasan una temporal para no pisar uno que se este subiendo)."""
    codigo = (RAIZ / "reconstruccion_v2.py").read_text(encoding="utf-8")
    codigo += MAIN_KAGGLE_V2.replace("@@NOMBRE@@", repr(nombre)).replace("@@GEOMETRIA@@", repr(geometria))
    slug = SLUG_DA3 if geometria == "da3" else SLUG_V2
    d = Path(carpeta) if carpeta else RAIZ / "trabajo" / f"kernel_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kaggle_escaneo_v2.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{USUARIO}/{slug}", title=slug, code_file="kaggle_escaneo_v2.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[DATASET], competition_sources=[], kernel_sources=[], model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return d


def recortar_cuadros(cuadros, maximo):
    """Deja `maximo` cuadros repartidos parejo entre los cuadros clave, renumerados."""
    rutas = sorted(cuadros.glob("cuadro_*.jpg"))
    if len(rutas) <= maximo:
        return len(rutas)
    quedan = {int(i) for i in np.linspace(0, len(rutas) - 1, maximo).round()}
    for i, p in enumerate(rutas):
        if i not in quedan:
            p.unlink()
    for k, p in enumerate(sorted(cuadros.glob("cuadro_*.jpg"))):
        p.rename(cuadros / f"tmp_{k:03d}.jpg")
    for p in sorted(cuadros.glob("tmp_*.jpg")):
        p.rename(cuadros / p.name.replace("tmp_", "cuadro_"))
    return maximo


def reconstruir_kaggle(cuadros, nombre, kernel_dir, slug):
    k = len(list(cuadros.glob("cuadro_*.jpg")))
    correr.avisar(f"{nombre}: subiendo {k} cuadros a Kaggle")
    subir_dataset(cuadros, nombre)
    correr.avisar(f"{nombre}: reconstruccion en Kaggle (T4)")
    correr.subir(kernel_dir)
    ok = correr.esperar(max_min=40, slug=slug)
    destino = correr.bajar(nombre, slug=slug)
    if not ok or not (destino / "nube.npz").exists():
        correr.mostrar_log(destino)
        sys.exit("el kernel fallo; arriba esta el final del log")
    return destino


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
    ap.add_argument("--cuadros", type=int, default=N_CUADROS, help="solo --v1: cuadros por tiempo")
    ap.add_argument("--max-cuadros", type=int, default=120, help="version 2: tope de cuadros clave (L4 de 24 GB)")
    ap.add_argument("--gpu", choices=["modal", "kaggle"], default="modal",
                    help="version 2: donde corre la reconstruccion (si Modal no tiene medio de pago, pasa a Kaggle)")
    ap.add_argument("--v1", action="store_true", help="version 1 en Kaggle (T4, 40 cuadros por tiempo)")
    ap.add_argument("--cable", action="store_true", help="traer el video por cable (MTP) en vez de wifi")
    ap.add_argument("--sin-abrir", action="store_true")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # Modal imprime caracteres que cp1252 no tiene
    if a.solo_local:
        local(Path(a.solo_local).resolve(), not a.sin_abrir)
        return
    if a.fotos:
        nombre = "escaneo_" + Path(a.fotos).name
    else:
        video = Path(a.video) if a.video else (traer_video() if a.cable else traer_video_wifi())
        nombre = "escaneo_" + video.stem
    if not a.v1:
        nombre += "_v2"
    cuadros = RAIZ / "trabajo" / nombre / "cuadros"
    shutil.rmtree(cuadros, ignore_errors=True)
    if a.fotos:
        k = cuadros_de_fotos(a.fotos, cuadros)
    elif a.v1:
        k = cuadros_de_video(video, cuadros, a.cuadros)
    else:
        k = cuadros_clave(video, cuadros, a.max_cuadros)
    if k < 3:
        sys.exit("hacen falta al menos 3 cuadros")
    if a.v1:
        destino = reconstruir_kaggle(cuadros, nombre, generar_kernel(nombre), SLUG)
    else:
        destino = None
        if a.gpu == "modal":
            import modal
            correr.avisar(f"{nombre}: {k} cuadros clave en Modal (VGGT + consistencia + MoGe-2 + Mask2Former)")
            try:
                destino = reconstruir_modal(cuadros, nombre)
            except modal.exception.InvalidError as e:
                if "payment method" not in str(e):
                    raise
                print("Modal pide un medio de pago para usar GPU: sigo en Kaggle (T4)", flush=True)
        if destino is None:
            k = recortar_cuadros(cuadros, MAX_KAGGLE)
            destino = reconstruir_kaggle(cuadros, nombre, generar_kernel_v2(nombre), SLUG_V2)
    correr.avisar(f"{nombre}: armando la nube y el grafo")
    local(destino, not a.sin_abrir)
    correr.avisar(f"{nombre}: listo")


if __name__ == "__main__":
    main()
