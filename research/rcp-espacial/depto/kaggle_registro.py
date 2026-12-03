"""Fase 2 del modo departamento, en un kernel privado de Kaggle (GPU T4), nunca en el PC: MapAnything con todas
las fotos juntas para sacar la pose de cada cámara.

Entrada: un dataset privado con vista_XX.npz por foto (rgb uint8, z float16 = la profundidad de MoGe-2 que ya
calculó el núcleo de esa foto, valido bool, K float32 en píxeles) y vistas.json con el nombre de cada foto.
Cada modo usa las mismas entradas y cambia lo que el modelo ignora:
  - completo: imagen + intrínsecos + profundidad métrica de MoGe-2.
  - calibrado: imagen + intrínsecos, sin profundidad.
  - solo_imagen: solo la imagen.
Salida en /kaggle/working: registro.npz (por modo: poses cámara->mundo, intrínsecos de entrada y de salida, escala
métrica, razón de profundidad salida/entrada y confianza mediana por vista) y registro.json (tiempos, versiones,
errores). depto/registrar.py reemplaza las constantes marcadas antes de subirlo.
"""
import glob
import json
import os
import subprocess
import sys
import time
import traceback

NOMBRE = "registro"  # @@NOMBRE@@
MODOS = ["completo", "calibrado", "solo_imagen"]  # @@MODOS@@

# el mismo commit que kaggle_multivista.py (fase 0 del 25-11)
MAPANYTHING = "git+https://github.com/facebookresearch/map-anything.git@3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9"
PESOS = "facebook/map-anything-apache"   # checkpoint con licencia Apache 2.0
PAQUETES = ["torch", "torchvision", "numpy", "transformers", "huggingface-hub", "timm", "uniception", "mapanything"]
SALIDA = "/kaggle/working"
IGNORAR = {   # modo -> (calibración, profundidad)
    "completo": (False, False),
    "calibrado": (False, True),
    "solo_imagen": (True, True),
}

t0 = time.time()
res = {"nombre": NOMBRE, "modos": MODOS, "tiempos": {}, "errores": [], "vistas": []}


def log(*a):
    print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)


def guardar_json():
    res["segundos"] = round(time.time() - t0, 1)
    with open(f"{SALIDA}/registro.json", "w") as f:
        json.dump(res, f, indent=1)


def versiones():
    import importlib.metadata as md
    out = {}
    for p in PAQUETES:
        try:
            out[p] = md.version(p)
        except md.PackageNotFoundError:
            pass
    return out


def main():
    t = time.time()
    subprocess.run(f"pip install -q '{MAPANYTHING}'", shell=True, check=True)
    res["tiempos"]["instalar"] = round(time.time() - t, 1)
    res["versiones"] = versiones()
    log("versiones", res["versiones"])

    import numpy as np
    import torch
    from mapanything.models import MapAnything
    from mapanything.utils.image import preprocess_inputs

    rutas = sorted(glob.glob("/kaggle/input/**/vista_*.npz", recursive=True))
    meta = sorted(glob.glob("/kaggle/input/**/vistas.json", recursive=True))
    res["vistas"] = json.load(open(meta[0])) if meta else [os.path.basename(r) for r in rutas]
    if not rutas:
        raise SystemExit("no hay vistas en /kaggle/input")
    vistas = [dict(np.load(r)) for r in rutas]
    log(len(vistas), "vistas", vistas[0]["rgb"].shape)

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    res["dispositivo"] = torch.cuda.get_device_name(0) if dev == "cuda" else "cpu"
    t = time.time()
    modelo = MapAnything.from_pretrained(PESOS).to(dev).eval()
    res["tiempos"]["pesos"] = round(time.time() - t, 1)

    salida = {}
    for modo in MODOS:
        try:
            ign_cal, ign_prof = IGNORAR[modo]
            views = []
            for v in vistas:
                z = v["z"].astype(np.float32)
                z[~(v["valido"] & np.isfinite(z) & (z > 0))] = 0.0      # MapAnything toma depth > 0 como válida
                views.append({"img": v["rgb"], "intrinsics": v["K"].astype(np.float32), "depth_z": z,
                              "is_metric_scale": torch.tensor([True])})
            proc = preprocess_inputs(views)
            t = time.time()
            with torch.no_grad():
                preds = modelo.infer(proc, memory_efficient_inference=True, use_amp=False, apply_mask=True,
                                     mask_edges=True, apply_confidence_mask=False,
                                     ignore_calibration_inputs=ign_cal, ignore_depth_inputs=ign_prof,
                                     ignore_depth_scale_inputs=ign_prof, ignore_pose_inputs=True,
                                     ignore_pose_scale_inputs=True)
            dt = time.time() - t
            # infer() deja también las entradas (proc) en la GPU: todo pasa por .cpu() antes de numpy
            a = lambda x: x[0].detach().float().cpu().numpy()
            razon, conf = [], []
            for p, q in zip(preds, proc):
                o = a(p["depth_z"])[..., 0]
                e = a(q["depth_z"])
                e = e[..., 0] if e.ndim == 3 else e
                mk = a(p["mask"])[..., 0] > 0.5
                ok = mk & (e > 0) & (o > 0) & np.isfinite(o)
                razon.append(float(np.median(o[ok] / e[ok])) if ok.any() else float("nan"))
                conf.append(float(np.median(a(p["conf"])[mk])) if mk.any() else float("nan"))
            salida[f"{modo}_poses"] = np.stack([a(p["camera_poses"]) for p in preds])
            salida[f"{modo}_intr"] = np.stack([a(p["intrinsics"]) for p in preds])
            salida[f"{modo}_intr_in"] = np.stack([a(q["intrinsics"]) for q in proc])
            salida[f"{modo}_escala"] = np.array([float(p["metric_scaling_factor"].reshape(-1)[0]) for p in preds])
            salida[f"{modo}_razon_profundidad"] = np.array(razon)
            salida[f"{modo}_conf"] = np.array(conf)
            res["tiempos"][modo] = round(dt, 1)
            log(f"modo {modo}: {dt:.1f} s")
        except Exception as e:
            res["errores"].append(f"{modo}: {e!r}")
            traceback.print_exc()
        np.savez_compressed(f"{SALIDA}/registro.npz", **salida)
        guardar_json()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        res["errores"].append(repr(e))
        traceback.print_exc()
    guardar_json()
    log("LISTO", json.dumps({k: v for k, v in res.items() if k != "vistas"}))
