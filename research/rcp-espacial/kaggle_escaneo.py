"""Escaneo 3D de varias vistas. Corre en Kaggle (GPU T4), nunca en el PC.

1. VGGT-1B (facebookresearch/vggt): poses de camara y profundidad consistentes entre todos los cuadros del video.
2. MoGe-2 en algunos cuadros: escala en metros (VGGT entrega la escena a una escala arbitraria).
3. Mask2Former ADE20K en cada cuadro: una etiqueta por punto (piso, cama, persona...).

Entrada: cuadros JPEG en un dataset privado (los sube escanear.py). Salida: /kaggle/working/nube.npz.
"""
import glob
import json
import os
import subprocess
import sys
import time
import traceback

NOMBRE = "escaneo"  # @@NOMBRE@@

VGGT_REPO, VGGT_COMMIT = "https://github.com/facebookresearch/vggt.git", "a288dd0f14786c93483e45524328726ab7b1b4ce"
MOGE_REPO, MOGE_COMMIT = "https://github.com/microsoft/MoGe.git", "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
SEGMENTADORES = ["facebook/mask2former-swin-large-ade-semantic", "nvidia/segformer-b5-finetuned-ade-640-640"]
LADO_VGGT = 518          # lado mayor de la entrada de VGGT (multiplo de 14)
CUADROS_ESCALA = 8       # cuadros donde MoGe-2 mide la escala metrica
CONF_PCT = 40            # se descarta el 40 % de los puntos con menor confianza
MAX_PUNTOS = 3_000_000
SALIDA = "/kaggle/working"

t0 = time.time()
info = {"nombre": NOMBRE, "errores": []}


def log(*a):
    print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)


def sh(cmd):
    log("$", cmd)
    subprocess.run(cmd, shell=True, check=True)


def clonar(repo, commit, destino):
    if not os.path.exists(destino):
        sh(f"git clone -q {repo} {destino}")
        sh(f"git -C {destino} checkout -q {commit}")
    sys.path.insert(0, destino)


def segmentar(imgs):
    import numpy as np
    import torch
    from transformers import AutoImageProcessor
    dev = torch.device("cuda")
    for nombre in SEGMENTADORES:
        try:
            proc = AutoImageProcessor.from_pretrained(nombre)
            if "mask2former" in nombre:
                from transformers import Mask2FormerForUniversalSegmentation as M
            else:
                from transformers import SegformerForSemanticSegmentation as M
            modelo = M.from_pretrained(nombre).to(dev).eval()
            salida = []
            for img in imgs:
                ent = proc(images=img, return_tensors="pt").to(dev)
                with torch.no_grad():
                    out = modelo(**ent)
                seg = proc.post_process_semantic_segmentation(out, target_sizes=[(img.height, img.width)])[0]
                salida.append(seg.cpu().numpy().astype(np.int16))
            etiquetas = {int(k): str(v) for k, v in modelo.config.id2label.items()}
            del modelo
            torch.cuda.empty_cache()
            return salida, etiquetas, nombre
        except Exception as e:
            info["errores"].append(f"segmentacion {nombre}: {e!r}")
            traceback.print_exc()
    return None, {}, None


def main():
    import numpy as np
    import torch
    import torch.nn.functional as F
    from PIL import Image

    rutas = sorted(glob.glob("/kaggle/input/**/cuadro_*.jpg", recursive=True))
    if not rutas:
        raise SystemExit("no hay cuadros en /kaggle/input")
    imgs = [Image.open(r).convert("RGB") for r in rutas]
    W0, H0 = imgs[0].size
    s = LADO_VGGT / max(W0, H0)
    w, h = int(round(W0 * s / 14) * 14), int(round(H0 * s / 14) * 14)
    S = len(imgs)
    log(f"{S} cuadros de {W0}x{H0}; VGGT a {w}x{h}")
    info.update(cuadros=S, tamano_original=[W0, H0], tamano_vggt=[w, h])
    peq = np.stack([np.asarray(im.resize((w, h), Image.BICUBIC)) for im in imgs])  # (S, h, w, 3)

    # 1. VGGT
    clonar(VGGT_REPO, VGGT_COMMIT, "/tmp/vggt")
    from vggt.models.vggt import VGGT
    from vggt.utils.pose_enc import pose_encoding_to_extri_intri
    from vggt.utils.geometry import unproject_depth_map_to_point_map
    dev = torch.device("cuda")
    cap = torch.cuda.get_device_capability()[0]
    dtype = torch.bfloat16 if cap >= 8 else torch.float16
    log("GPU", torch.cuda.get_device_name(0), "dtype", dtype)
    modelo = VGGT.from_pretrained("facebook/VGGT-1B").to(dev).eval()
    x = torch.from_numpy(peq).permute(0, 3, 1, 2).float().div(255).to(dev)
    with torch.no_grad(), torch.autocast("cuda", dtype=dtype):
        pred = modelo(x)
    extr, intr = pose_encoding_to_extri_intri(pred["pose_enc"], x.shape[-2:])
    prof = pred["depth"][0].float().cpu().numpy()            # (S, h, w, 1)
    conf = pred["depth_conf"][0].float().cpu().numpy()       # (S, h, w)
    extr = extr[0].float().cpu().numpy()
    intr = intr[0].float().cpu().numpy()
    del modelo, pred, x
    torch.cuda.empty_cache()
    puntos = unproject_depth_map_to_point_map(prof, extr, intr)   # (S, h, w, 3), mundo = camara del cuadro 0
    log("VGGT listo; memoria pico GB", round(torch.cuda.max_memory_allocated() / 1e9, 1))

    # 2. escala en metros con MoGe-2
    clonar(MOGE_REPO, MOGE_COMMIT, "/tmp/MoGe")
    sh(f"pip install -q --no-deps '{UTILS3D}'")
    from moge.model.v2 import MoGeModel
    moge = MoGeModel.from_pretrained("Ruicheng/moge-2-vitl-normal").to(dev).eval()
    razones = []
    for i in np.linspace(0, S - 1, min(CUADROS_ESCALA, S)).round().astype(int):
        xi = torch.from_numpy(np.asarray(imgs[i])).permute(2, 0, 1).float().div(255).to(dev)
        with torch.no_grad():
            out = moge.infer(xi, use_fp16=True)
        dm = out["depth"][None, None].float()
        dm = torch.nan_to_num(dm, nan=0.0, posinf=0.0)
        dm = F.interpolate(dm, size=(h, w), mode="nearest")[0, 0].cpu().numpy()
        dv = prof[i, ..., 0]
        ok = (dm > 0.1) & (dv > 1e-6) & (conf[i] > np.percentile(conf[i], 50))
        if ok.sum() > 500:
            razones.append(float(np.median(dm[ok] / dv[ok])))
    del moge
    torch.cuda.empty_cache()
    escala = float(np.median(razones)) if razones else 1.0
    dispersion = float(np.std(razones) / escala) if len(razones) > 1 else None
    log("escala metrica", round(escala, 4), "por cuadro", [round(r, 3) for r in razones])
    info.update(escala=escala, escala_por_cuadro=razones, dispersion_escala=dispersion)

    # 3. segmentacion por cuadro
    segs, etiquetas, segmentador = segmentar(imgs)
    if segs is not None:
        lab = np.stack([np.asarray(Image.fromarray(sg.astype(np.int32)).resize((w, h), Image.NEAREST))
                        for sg in segs]).astype(np.int16)
    else:
        lab = np.full((S, h, w), -1, np.int16)
    info["segmentador"] = segmentador

    # 4. nube fusionada
    umbral = np.percentile(conf, CONF_PCT)
    sel = (conf > umbral) & np.isfinite(puntos).all(-1)
    idx = np.flatnonzero(sel.ravel())
    if len(idx) > MAX_PUNTOS:
        idx = np.sort(np.random.default_rng(0).choice(idx, MAX_PUNTOS, replace=False))
    cuadro = (idx // (h * w)).astype(np.uint16)
    extr_m = extr.copy()
    extr_m[:, :, 3] *= escala
    np.savez_compressed(
        f"{SALIDA}/nube.npz",
        puntos=(puntos.reshape(-1, 3)[idx] * escala).astype(np.float32),
        colores=peq.reshape(-1, 3)[idx],
        etiquetas=lab.reshape(-1)[idx],
        conf=conf.reshape(-1)[idx].astype(np.float16),
        cuadro=cuadro,
        extrinsecos=extr_m.astype(np.float32),
        intrinsecos=intr.astype(np.float32),
        tamano=np.array([w, h]),
        nombres_clases=json.dumps(etiquetas),
        miniaturas=peq[:, ::2, ::2],
    )
    info.update(puntos=int(len(idx)), segundos=round(time.time() - t0, 1),
                modelos=["facebook/VGGT-1B", "Ruicheng/moge-2-vitl-normal", segmentador])
    json.dump(info, open(f"{SALIDA}/info.json", "w"), indent=1)
    log("LISTO", json.dumps(info)[:600])


if __name__ == "__main__":
    main()
