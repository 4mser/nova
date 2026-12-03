"""Parte con redes neuronales. Corre en Kaggle (GPU T4), nunca en el PC.

1. MoGe-2 (microsoft/MoGe, commit fijo de la version 2): nube de puntos en metros, normales e intrinsecos.
2. Mask2Former ADE20K (150 clases: piso, cama, sofa, persona, escalera...): una etiqueta por pixel.
   Si la segmentacion falla, sigue igual: la geometria funciona sin etiquetas.

Salida: /kaggle/working/mapas.npz (lo lee estado_mundo.py en el PC) y /kaggle/working/info.json.
correr.py reemplaza las tres constantes de abajo antes de subir el script.
"""
import base64
import io
import json
import os
import subprocess
import sys
import time
import traceback
import urllib.request

FOTO_B64 = None  # @@FOTO@@
FOV_X = None  # @@FOV@@
NOMBRE = "ejemplo"  # @@NOMBRE@@

MOGE_REPO = "https://github.com/microsoft/MoGe.git"
MOGE_COMMIT = "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"  # ultima version antes de MoGe-3
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
MOGE_PESOS = "Ruicheng/moge-2-vitl-normal"
SEGMENTADORES = ["facebook/mask2former-swin-large-ade-semantic", "nvidia/segformer-b5-finetuned-ade-640-640"]
EJEMPLO = ("https://raw.githubusercontent.com/microsoft/MoGe/" + MOGE_COMMIT + "/example_images/01_HouseIndoor.jpg")
LADO_MAX = 1024
SALIDA = "/kaggle/working"
# Recorte de personas antes de MoGe-2 (diseño en docs/diseno_personas_aviso.md): el mundo se arma sin ellas y las
# personas se siguen aparte. Mask2Former ve la foto a 384×384, así que su máscara se agranda ~3 px a esa escala:
# 8 px a lo alto y 6 a lo ancho en 768×1024. Relleno gris; la prueba experimentos/prueba_relleno.py lo compara.
MARGEN_PERSONA = (8, 6)
GRIS = 127

t0 = time.time()
info = {"nombre": NOMBRE, "errores": []}


def log(*a):
    print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)


def sh(cmd):
    log("$", cmd)
    subprocess.run(cmd, shell=True, check=True)


def cargar_foto():
    from PIL import Image, ImageOps
    if FOTO_B64:
        img = Image.open(io.BytesIO(base64.b64decode(FOTO_B64)))
        info["fuente"] = "foto embebida"
    else:
        datos = urllib.request.urlopen(EJEMPLO, timeout=60).read()
        img = Image.open(io.BytesIO(datos))
        info["fuente"] = EJEMPLO
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > LADO_MAX:  # correr.py ya la achica; esto es para el ejemplo
        f = LADO_MAX / max(img.size)
        img = img.resize((round(img.width * f), round(img.height * f)), Image.LANCZOS)
    return img


def correr_moge(img):
    import numpy as np
    import torch
    if not os.path.exists("/tmp/MoGe"):
        sh(f"git clone -q {MOGE_REPO} /tmp/MoGe")
        sh(f"git -C /tmp/MoGe checkout -q {MOGE_COMMIT}")
    sh(f"pip install -q --no-deps '{UTILS3D}'")
    sys.path.insert(0, "/tmp/MoGe")
    from moge.model.v2 import MoGeModel
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log("dispositivo", dev, torch.cuda.get_device_name(0) if dev.type == "cuda" else "")
    modelo = MoGeModel.from_pretrained(MOGE_PESOS).to(dev).eval()
    x = torch.tensor(np.asarray(img) / 255.0, dtype=torch.float32, device=dev).permute(2, 0, 1)
    with torch.no_grad():
        out = modelo.infer(x, fov_x=FOV_X, use_fp16=dev.type == "cuda")
    res = {k: v.detach().float().cpu().numpy() for k, v in out.items()}
    log("moge listo:", {k: v.shape for k, v in res.items()})
    del modelo
    torch.cuda.empty_cache()
    return res


def correr_segmentacion(img):
    import numpy as np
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
            entradas = proc(images=img, return_tensors="pt").to(dev)
            with torch.no_grad():
                out = modelo(**entradas)
            seg = proc.post_process_semantic_segmentation(out, target_sizes=[(img.height, img.width)])[0]
            seg = seg.cpu().numpy().astype(np.int16)
            etiquetas = {int(k): str(v) for k, v in modelo.config.id2label.items()}
            log("segmentacion lista con", nombre, "clases presentes:",
                sorted({etiquetas.get(int(i), "?") for i in np.unique(seg)}))
            return seg, etiquetas, nombre
        except Exception as e:  # se prueba el siguiente; la geometria no depende de esto
            info["errores"].append(f"segmentacion {nombre}: {e!r}")
            log("fallo", nombre, repr(e))
            traceback.print_exc()
    return None, {}, None


def recortar_personas(rgb, seg, etiquetas):
    """Foto para MoGe-2 sin las personas: la máscara de `person` agrandada y rellena de gris.
    Devuelve (foto rellena, máscara). Si la segmentación falló, (foto sin tocar, None): no se recorta."""
    import numpy as np
    from scipy import ndimage
    if seg is None:
        return rgb, None
    ids = [k for k, v in etiquetas.items() if str(v).split(",")[0].strip() == "person"]
    masc = np.isin(seg, ids)
    if masc.any():
        ry, rx = MARGEN_PERSONA
        masc = ndimage.binary_dilation(masc, structure=np.ones((2 * ry + 1, 2 * rx + 1), bool))
    out = rgb.copy()
    out[masc] = GRIS
    return out, masc


def main():
    import numpy as np
    from PIL import Image
    img = cargar_foto()
    info["tamano"] = [img.width, img.height]
    log("foto", img.size, info["fuente"][:80])
    # primero Mask2Former: con su máscara se sacan las personas de lo que ve MoGe-2
    seg, etiquetas, segmentador = correr_segmentacion(img)
    rgb = np.asarray(img, dtype=np.uint8)
    rellena, masc = recortar_personas(rgb, seg, etiquetas)
    if seg is not None and not any(str(v).split(",")[0].strip() == "person" for v in etiquetas.values()):
        info["errores"].append("la segmentación no tiene la clase person: no se recortó a nadie")
    info["personas_recortadas_px"] = int(masc.sum()) if masc is not None else None
    if masc is None:
        info["errores"].append("sin segmentación: MoGe-2 recibió la foto entera, con personas si las hay")
    geo = correr_moge(Image.fromarray(rellena))
    puntos = geo["points"].astype(np.float32)
    puntos[~np.isfinite(puntos)] = np.nan
    if masc is not None:          # lo que tapaba una persona no se vio: fuera de la nube
        geo["mask"] = geo["mask"].astype(bool) & ~masc
    datos = dict(
        rgb=np.asarray(img, dtype=np.uint8),
        puntos=puntos,
        normales=geo.get("normal", np.zeros_like(puntos)).astype(np.float16),
        valido=geo["mask"].astype(bool),
        intrinsecos=geo["intrinsics"].astype(np.float32),
        etiquetas=(seg if seg is not None else np.full(puntos.shape[:2], -1, np.int16)),
        nombres_clases=json.dumps(etiquetas),
    )
    if masc is not None:          # sin segmentación no se sabe: la clave falta, no vale «cero personas»
        datos["mascara_personas"] = masc
    np.savez_compressed(f"{SALIDA}/mapas.npz", **datos)
    info.update(modelo_geometria="MoGe-2 " + MOGE_PESOS, segmentador=segmentador, fov_x_dado=FOV_X,
                segundos=round(time.time() - t0, 1))
    json.dump(info, open(f"{SALIDA}/info.json", "w"), indent=1)
    log("LISTO", json.dumps(info))


if __name__ == "__main__":
    main()
