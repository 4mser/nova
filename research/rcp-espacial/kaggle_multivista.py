"""Fase 0 del escaneo guiado por fotos: unir cada foto nueva a las anteriores. Corre en Kaggle (CPU), nunca en el PC.

1. MoGe-2 por foto, con el mismo commit y los mismos pesos que kaggle_modelos.py. Si una foto no trae FOV
   (un cuadro de video), una pasada rapida lo estima, y se usa la mediana de esas fotos.
2. Mask2Former ADE20K por foto. Cada una queda en vista_i/mapas.npz, el mismo formato de la foto sola, asi que
   estado_mundo.py la lee igual. Esto se guarda ANTES de instalar MapAnything.
3. MapAnything (checkpoint Apache) se instala despues y corre en un proceso aparte, para que un cambio de versiones
   no rompa lo ya guardado. Cada grupo es uno de tres modos:
     - completo: todas las vistas con imagen + intrinsecos + profundidad de MoGe-2; las poses salen del modelo.
     - incremental: como se escaneara de verdad. Las vistas anteriores entran con la pose que dejo el grupo `fuente`
       y la ultima, la foto nueva, sin pose.
     - solo_imagen: la misma corrida sin intrinsecos ni profundidad, para ver cuanto aporta MoGe-2.

multivista.py reemplaza las cuatro constantes de abajo antes de subir el script.
Salida en /kaggle/working: vista_i/mapas.npz, registro.npz (una entrada por grupo), mapanything.json, info.json.
"""
import base64
import io
import json
import math
import os
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager

CUADROS_B64 = None  # @@CUADROS@@
FOV_X = None  # @@FOV@@
NOMBRE = "multivista"  # @@NOMBRE@@
GRUPOS = []  # @@GRUPOS@@

# iguales a kaggle_modelos.py (tests/test_multivista.py lo revisa)
MOGE_REPO = "https://github.com/microsoft/MoGe.git"
MOGE_COMMIT = "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"  # ultima version antes de MoGe-3
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
MOGE_PESOS = "Ruicheng/moge-2-vitl-normal"
SEGMENTADORES = ["facebook/mask2former-swin-large-ade-semantic", "nvidia/segformer-b5-finetuned-ade-640-640"]

MAPANYTHING = "git+https://github.com/facebookresearch/map-anything.git@3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9"
MAPANYTHING_PESOS = "facebook/map-anything-apache"
PAQUETES = ["torch", "torchvision", "numpy", "opencv-python", "opencv-python-headless", "transformers",
            "huggingface-hub", "timm", "uniception", "mapanything"]
SALIDA = "/kaggle/working"

t0 = time.time()
info = {"nombre": NOMBRE, "errores": [], "tiempos": {}}


def log(*a):
    print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)


def sh(cmd):
    log("$", cmd)
    subprocess.run(cmd, shell=True, check=True)


@contextmanager
def cronometro(clave):
    t = time.time()
    try:
        yield
    finally:
        info["tiempos"][clave] = round(time.time() - t, 1)
        log(f"{clave}: {info['tiempos'][clave]} s")


def versiones():
    import importlib.metadata as md
    out = {}
    for p in PAQUETES:
        try:
            out[p] = md.version(p)
        except md.PackageNotFoundError:
            pass
    return out


def guardar_info():
    info["segundos"] = round(time.time() - t0, 1)
    with open(f"{SALIDA}/info.json", "w") as f:
        json.dump(info, f, indent=1)


def cargar_cuadros():
    """Fotos embebidas en el script (pocas) o en un dataset privado adjunto (vista_00.jpg, vista_01.jpg...)."""
    from PIL import Image, ImageOps
    if CUADROS_B64:
        fuentes = [io.BytesIO(base64.b64decode(b)) for b in CUADROS_B64]
    else:
        import glob
        fuentes = sorted(glob.glob("/kaggle/input/**/vista_*.jpg", recursive=True))
        info["rutas"] = fuentes
    if not fuentes:
        raise SystemExit("no hay fotos: ni embebidas ni en /kaggle/input")
    return [ImageOps.exif_transpose(Image.open(f)).convert("RGB") for f in fuentes]


def fov_desde_intrinsecos(K):
    """FOV horizontal en grados desde los intrinsecos normalizados de MoGe (fx dividido por el ancho)."""
    return math.degrees(2 * math.atan(0.5 / float(K[0, 0])))


def preparar_moge():
    import torch
    if not os.path.exists("/tmp/MoGe"):
        sh(f"git clone -q {MOGE_REPO} /tmp/MoGe")
        sh(f"git -C /tmp/MoGe checkout -q {MOGE_COMMIT}")
    sh(f"pip install -q --no-deps '{UTILS3D}'")
    sys.path.insert(0, "/tmp/MoGe")
    from moge.model.v2 import MoGeModel
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log("dispositivo", dev, "hilos", torch.get_num_threads())
    return MoGeModel.from_pretrained(MOGE_PESOS).to(dev).eval(), dev


def correr_moge(modelo, dev, img, fov_x, nivel=9):
    import numpy as np
    import torch
    x = torch.tensor(np.asarray(img) / 255.0, dtype=torch.float32, device=dev).permute(2, 0, 1)
    with torch.no_grad():
        out = modelo.infer(x, fov_x=fov_x, resolution_level=nivel, use_fp16=dev.type == "cuda")
    return {k: v.detach().float().cpu().numpy() for k, v in out.items()}


def preparar_segmentador():
    import torch
    from transformers import AutoImageProcessor
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    for nombre in SEGMENTADORES:
        try:
            proc = AutoImageProcessor.from_pretrained(nombre)
            if "mask2former" in nombre:
                from transformers import Mask2FormerForUniversalSegmentation as M
            else:
                from transformers import SegformerForSemanticSegmentation as M
            modelo = M.from_pretrained(nombre).to(dev).eval()
            etiquetas = {int(k): str(v) for k, v in modelo.config.id2label.items()}
            return {"proc": proc, "modelo": modelo, "dev": dev, "nombre": nombre, "etiquetas": etiquetas}
        except Exception as e:  # se prueba el siguiente; la geometria no depende de esto
            info["errores"].append(f"segmentador {nombre}: {e!r}")
            traceback.print_exc()
    return None


def segmentar(seg, img):
    import numpy as np
    import torch
    entradas = seg["proc"](images=img, return_tensors="pt").to(seg["dev"])
    with torch.no_grad():
        out = seg["modelo"](**entradas)
    lab = seg["proc"].post_process_semantic_segmentation(out, target_sizes=[(img.height, img.width)])[0]
    return lab.cpu().numpy().astype(np.int16)


def guardar_vista(i, img, geo, lab, etiquetas):
    import numpy as np
    puntos = geo["points"].astype(np.float32)
    puntos[~np.isfinite(puntos)] = np.nan
    d = f"{SALIDA}/vista_{i}"
    os.makedirs(d, exist_ok=True)
    np.savez_compressed(
        f"{d}/mapas.npz",
        rgb=np.asarray(img, dtype=np.uint8),
        puntos=puntos,
        normales=geo.get("normal", np.zeros_like(puntos)).astype(np.float16),
        valido=geo["mask"].astype(bool),
        intrinsecos=geo["intrinsics"].astype(np.float32),
        etiquetas=(lab if lab is not None else np.full(puntos.shape[:2], -1, np.int16)),
        nombres_clases=json.dumps(etiquetas),
    )


# Corre en un proceso aparte despues de instalar MapAnything. Lee /tmp/ma_config.json.
MA_SCRIPT = r'''
import json, os, sys, time, traceback
import importlib.metadata as md
cfg = json.load(open("/tmp/ma_config.json"))
res = {"tiempos": {}, "errores": [], "grupos": {}}
ver = {}
for p in cfg["paquetes"]:
    try:
        ver[p] = md.version(p)
    except Exception:
        pass
res["versiones"] = ver
print("versiones con MapAnything:", ver, flush=True)

import numpy as np
import torch
from mapanything.models import MapAnything
from mapanything.utils.image import preprocess_inputs

def guardar(salida):
    np.savez_compressed(cfg["salida"] + "/registro.npz", **salida)
    json.dump(res, open(cfg["salida"] + "/mapanything.json", "w"), indent=1)

dev = "cuda" if torch.cuda.is_available() else "cpu"
t = time.time()
modelo = MapAnything.from_pretrained(cfg["pesos"]).to(dev).eval()
res["tiempos"]["pesos"] = round(time.time() - t, 1)
print("pesos de MapAnything:", res["tiempos"]["pesos"], "s", flush=True)
vistas = [dict(np.load(cfg["salida"] + f"/vista_{i}/mapas.npz")) for i in range(cfg["n"])]
salida = {}
for nombre, idx, modo, fuente in cfg["grupos"]:
    try:
        views = []
        poses_in = np.full((len(idx), 4, 4), np.nan, np.float32)
        for k, i in enumerate(idx):
            m = vistas[i]
            H, W = m["rgb"].shape[:2]
            K = (m["intrinsecos"].astype(np.float64) * np.array([[W], [H], [1.0]])).astype(np.float32)
            z = m["puntos"][..., 2].astype(np.float32)
            z[~(m["valido"] & np.isfinite(z) & (z > 0))] = 0.0      # MapAnything toma depth > 0 como valida
            v = {"img": m["rgb"], "intrinsics": K, "depth_z": z, "is_metric_scale": torch.tensor([True])}
            if modo == "incremental" and k < len(idx) - 1:          # las anteriores, con la pose que ya tienen
                previas = cfg["grupos_idx"][fuente]
                P = salida[fuente + "_poses"][previas.index(i)]
                poses_in[k] = P
                v["camera_poses"] = torch.from_numpy(P.astype(np.float32))
            views.append(v)
        proc = preprocess_inputs(views)
        solo = modo == "solo_imagen"
        t = time.time()
        with torch.no_grad():
            preds = modelo.infer(proc, memory_efficient_inference=False, use_amp=False, apply_mask=True,
                                 mask_edges=True, apply_confidence_mask=False,
                                 ignore_calibration_inputs=solo, ignore_depth_inputs=solo,
                                 ignore_depth_scale_inputs=solo, ignore_pose_inputs=modo != "incremental",
                                 ignore_pose_scale_inputs=modo != "incremental")
        dt = time.time() - t
        a = lambda x: x[0].detach().float().cpu().numpy()
        salida[nombre + "_poses"] = np.stack([a(p["camera_poses"]) for p in preds])
        salida[nombre + "_poses_in"] = poses_in
        salida[nombre + "_intr"] = np.stack([a(p["intrinsics"]) for p in preds])
        salida[nombre + "_intr_in"] = np.stack([q["intrinsics"][0].numpy() for q in proc])
        salida[nombre + "_depth"] = np.stack([a(p["depth_z"])[..., 0] for p in preds]).astype(np.float32)
        salida[nombre + "_depth_in"] = np.stack([q["depth_z"][0].numpy() for q in proc]).astype(np.float32)
        salida[nombre + "_pts_cam"] = np.stack([a(p["pts3d_cam"]) for p in preds]).astype(np.float16)
        salida[nombre + "_mask"] = np.stack([a(p["mask"])[..., 0] > 0.5 for p in preds])
        salida[nombre + "_conf"] = np.stack([a(p["conf"]) for p in preds]).astype(np.float16)
        salida[nombre + "_escala"] = np.array([float(p["metric_scaling_factor"].reshape(-1)[0]) for p in preds])
        res["grupos"][nombre] = {"vistas": idx, "modo": modo, "fuente": fuente, "segundos": round(dt, 1),
                                 "tam": list(salida[nombre + "_depth"].shape)}
        print(f"grupo {nombre} ({modo}, vistas {idx}): {dt:.1f} s", flush=True)
    except Exception as e:
        res["errores"].append(f"{nombre}: {e!r}")
        traceback.print_exc()
    guardar(salida)
'''


def correr_mapanything(n):
    with cronometro("mapanything_instalar"):
        sh(f"pip install -q '{MAPANYTHING}'")
    cfg = {"n": n, "grupos": GRUPOS, "grupos_idx": {g[0]: list(g[1]) for g in GRUPOS}, "pesos": MAPANYTHING_PESOS,
           "salida": SALIDA, "paquetes": PAQUETES}
    with open("/tmp/ma_config.json", "w") as f:
        json.dump(cfg, f)
    with open("/tmp/ma_correr.py", "w") as f:
        f.write(MA_SCRIPT)
    with cronometro("mapanything_proceso"):
        r = subprocess.run([sys.executable, "/tmp/ma_correr.py"])
    info["mapanything_codigo_salida"] = r.returncode
    if os.path.exists(f"{SALIDA}/mapanything.json"):
        with open(f"{SALIDA}/mapanything.json") as f:
            info["mapanything"] = json.load(f)


def main():
    import numpy as np
    info["python"] = sys.version.split()[0]
    info["versiones_antes"] = versiones()
    imgs = cargar_cuadros()
    fovs = list(FOV_X) if FOV_X else [None] * len(imgs)
    info["tamanos"] = [list(im.size) for im in imgs]
    log("fotos", info["tamanos"], "fov dados", fovs)

    with cronometro("moge_instalar_y_pesos"):
        modelo, dev = preparar_moge()
    sin_fov = [i for i, f in enumerate(fovs) if f is None]
    if sin_fov:  # solo pasa con cuadros de video: una foto trae su FOV en el EXIF
        with cronometro("moge_estimar_fov"):
            est = [fov_desde_intrinsecos(correr_moge(modelo, dev, imgs[i], None, nivel=0)["intrinsics"])
                   for i in sin_fov]
        info["fov_estimados"] = [round(f, 2) for f in est]
        mediana = float(np.median(est))
        for i in sin_fov:
            fovs[i] = round(mediana, 2)
    info["fov_usados"] = fovs
    geos = []
    for i, im in enumerate(imgs):
        with cronometro(f"moge_{i}"):
            geos.append(correr_moge(modelo, dev, im, fovs[i]))
    del modelo

    with cronometro("seg_pesos"):
        seg = preparar_segmentador()
    info["segmentador"] = seg["nombre"] if seg else None
    for i, (im, geo) in enumerate(zip(imgs, geos)):
        lab = None
        if seg:
            try:
                with cronometro(f"seg_{i}"):
                    lab = segmentar(seg, im)
            except Exception as e:
                info["errores"].append(f"segmentacion vista {i}: {e!r}")
                traceback.print_exc()
        guardar_vista(i, im, geo, lab, seg["etiquetas"] if seg else {})
    del seg
    guardar_info()  # lo de MoGe-2 queda guardado aunque MapAnything falle

    try:
        correr_mapanything(len(imgs))
    except Exception as e:
        info["errores"].append(f"mapanything: {e!r}")
        traceback.print_exc()
    guardar_info()
    log("LISTO", json.dumps({k: v for k, v in info.items() if k != "mapanything"}))


if __name__ == "__main__":
    main()
