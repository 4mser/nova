"""Segunda prueba del recorte de personas para MoGe-2 (corre en Kaggle, CPU; nunca en el PC).

La primera prueba (kaggle_relleno.py) mostró que tapar una silueta con gris o Telea mueve la geometría del resto.
Le faltaban dos cosas para decidir, y esta prueba las agrega:
- un control de ruido: la misma foto limpia recomprimida en JPEG q80, como hace guiado.py con las fotos grandes;
- el caso que decide: una persona real pegada en la foto, que MoGe-2 ve tal cual, y que se saca después invalidando
  sus puntos («recortar después»).
Las tres variantes usan la misma huella: la máscara de la persona pegada agrandada 8×6 px, como en producción.
1) gris: la huella rellena de gris 127 (lo que hace hoy kaggle_modelos.py);
2) telea: la huella rellena con OpenCV Telea (clásico, sin red);
3) despues: la persona pegada se deja en la foto y la huella se invalida después de MoGe-2.

La persona sale de una foto pública de Pexels (8460125: un médico y un paciente sentados), segmentada aquí con
Mask2Former. Es un sustituto: la postura no es de pie ni acostada (para «acostado» se gira 90°). La prueba de verdad
son fotos del mismo lugar con y sin una persona.

Salida en /kaggle/working:
- v2_<foto>.npz: a media resolución, los puntos, las normales y la máscara de validez de cada variante, más la huella
  de cada caso. El PC arma con ellos el estado del mundo (estado_mundo.construir_estado) y lo compara.
- metricas.json: las métricas de la primera prueba, por continuidad, y los tiempos.
- persona_*.png: vistas previas.
experimentos/prueba_relleno_v2.py reemplaza DATOS_B64 antes de subir el script.
"""
import base64
import io
import json
import os
import subprocess
import sys
import time
import urllib.request

DATOS_B64 = None  # @@DATOS@@

MOGE_REPO = "https://github.com/microsoft/MoGe.git"
MOGE_COMMIT = "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"  # el mismo de kaggle_modelos.py
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
MOGE_PESOS = "Ruicheng/moge-2-vitl-normal"
SEGMENTADOR = "facebook/mask2former-swin-large-ade-semantic"
PERSONA_URL = "https://images.pexels.com/photos/8460125/pexels-photo-8460125.jpeg?auto=compress&cs=tinysrgb&w=1280"
MARGEN = (8, 6)          # el de producción (kaggle_modelos.MARGEN_PERSONA)
SALIDA = "/kaggle/working"
ANILLO_PX = 16
TOL_PISO_M = 0.03
t0 = time.time()


def log(*a):
    print(f"[{time.time() - t0:7.1f}s]", *a, flush=True)


def sh(cmd):
    log("$", cmd)
    subprocess.run(cmd, shell=True, check=True)


def cargar_moge():
    import torch
    if not os.path.exists("/tmp/MoGe"):
        sh(f"git clone -q {MOGE_REPO} /tmp/MoGe")
        sh(f"git -C /tmp/MoGe checkout -q {MOGE_COMMIT}")
    sh(f"pip install -q --no-deps '{UTILS3D}'")
    sys.path.insert(0, "/tmp/MoGe")
    from moge.model.v2 import MoGeModel
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log("dispositivo", dev)
    return MoGeModel.from_pretrained(MOGE_PESOS).to(dev).eval(), dev


def inferir(modelo, dev, rgb, fov):
    import numpy as np
    import torch
    x = torch.tensor(rgb / 255.0, dtype=torch.float32, device=dev).permute(2, 0, 1)
    t = time.time()
    with torch.no_grad():
        out = modelo.infer(x, fov_x=fov, use_fp16=dev.type == "cuda")
    P = out["points"].float().cpu().numpy()
    N = out["normal"].float().cpu().numpy() if "normal" in out else np.zeros_like(P)
    ok = out["mask"].cpu().numpy().astype(bool) & np.isfinite(P).all(-1)
    return P, N, ok, time.time() - t


def persona_recortada():
    """La persona más grande de la foto de Pexels: (rgb, máscara) recortados a su caja. Sin red local: en Kaggle."""
    import numpy as np
    import torch
    from PIL import Image
    from scipy import ndimage
    from transformers import AutoImageProcessor, Mask2FormerForUniversalSegmentation
    datos = urllib.request.urlopen(urllib.request.Request(PERSONA_URL, headers={"User-Agent": "Mozilla/5.0"}),
                                   timeout=60).read()
    img = Image.open(io.BytesIO(datos)).convert("RGB")
    proc = AutoImageProcessor.from_pretrained(SEGMENTADOR)
    modelo = Mask2FormerForUniversalSegmentation.from_pretrained(SEGMENTADOR).eval()
    with torch.no_grad():
        out = modelo(**proc(images=img, return_tensors="pt"))
    seg = proc.post_process_semantic_segmentation(out, target_sizes=[(img.height, img.width)])[0].numpy()
    ids = [k for k, v in modelo.config.id2label.items() if str(v).split(",")[0].strip() == "person"]
    masc = np.isin(seg, ids)
    lab, n = ndimage.label(masc)
    if n == 0:
        raise RuntimeError("no hay persona en la foto de Pexels")
    k = int(np.argmax(np.bincount(lab.ravel())[1:])) + 1
    m = ndimage.binary_fill_holes(lab == k)
    vs, us = np.nonzero(m)
    caja = (slice(vs.min(), vs.max() + 1), slice(us.min(), us.max() + 1))
    rgb = np.asarray(img)[caja]
    log("persona de Pexels:", rgb.shape, "px de persona", int(m.sum()))
    del modelo
    return rgb, m[caja]


def pegar(rgb, persona, postura, frac, cu, cv):
    """Pega la persona escalada a ~frac del área. De pie: (cu, cv) son los pies; acostada (girada 90°): el centro.
    Devuelve (foto con la persona, máscara exacta de la persona)."""
    import numpy as np
    from PIL import Image
    prgb, pm = persona
    if postura == "acostado":
        prgb, pm = np.rot90(prgb), np.rot90(pm)
    H, W = rgb.shape[:2]
    s = float(np.sqrt(frac * H * W / pm.sum()))
    h, w = max(int(round(pm.shape[0] * s)), 2), max(int(round(pm.shape[1] * s)), 2)
    h, w = min(h, H - 2), min(w, W - 2)
    prgb = np.asarray(Image.fromarray(np.ascontiguousarray(prgb)).resize((w, h), Image.LANCZOS))
    pm = np.asarray(Image.fromarray(np.ascontiguousarray(pm).astype(np.uint8) * 255).resize((w, h), Image.NEAREST)) > 127
    top = int(round(cv - h)) if postura == "de pie" else int(round(cv - h / 2))
    left = int(round(cu - w / 2))
    top, left = int(np.clip(top, 0, H - h)), int(np.clip(left, 0, W - w))
    out = rgb.copy()
    masc = np.zeros((H, W), bool)
    masc[top:top + h, left:left + w] = pm
    out[top:top + h, left:left + w][pm] = prgb[pm]
    return out, masc


def dilatar(m, ry, rx):
    import numpy as np
    from scipy import ndimage
    return ndimage.binary_dilation(m, structure=np.ones((2 * ry + 1, 2 * rx + 1), bool))


def plano(P):
    import numpy as np
    c = P.mean(0)
    n = np.linalg.svd(P - c, full_matrices=False)[2][-1]
    d = -n @ c
    if d < 0:
        n, d = -n, -d
    return n, d


def metricas(Pr, okr, Pt, okt, hueco, piso_ref):
    """Las mismas de la primera prueba (puntos en el marco de la cámara), por continuidad."""
    import numpy as np
    anillo = dilatar(hueco, ANILLO_PX, ANILLO_PX) & ~hueco
    fuera = ~hueco & okr
    comun = fuera & okt
    resto = comun & ~anillo
    zr, zt = Pr[..., 2], Pt[..., 2]
    dz = np.abs(zt - zr)
    m = dict(p95_dz_resto_cm=float(np.percentile(dz[resto], 95) * 100),
             p95_dz_anillo_cm=float(np.percentile(dz[anillo & comun], 95) * 100) if (anillo & comun).any() else None,
             escala=float(np.median(zt[resto] / zr[resto])), px_hueco=int(hueco.sum()))
    piso = piso_ref & resto
    if piso.sum() > 2000:
        nr, dr = plano(Pr[piso])
        nt, dt = plano(Pt[piso])
        m.update(giro_piso_grados=float(np.degrees(np.arccos(min(1.0, abs(nr @ nt))))),
                 dif_altura_cm=float((dt - dr) * 100))
    return m


def media(a):
    """Media resolución (cada 2 píxeles): basta para la grilla de 5 cm y deja la salida en decenas de MB."""
    return a[::2, ::2]


def vista(nombre, img, escala=4):
    from PIL import Image
    Image.fromarray(img).resize((img.shape[1] // escala, img.shape[0] // escala)).save(f"{SALIDA}/{nombre}.png")


def main():
    import cv2
    import numpy as np
    from PIL import Image
    datos = json.loads(base64.b64decode(DATOS_B64))
    persona = persona_recortada()
    modelo, dev = cargar_moge()
    salida = dict(fotos=[], tiempos_s=[], dispositivo=str(dev), margen=list(MARGEN))
    for k, f in enumerate(datos["fotos"]):
        rgb = np.asarray(Image.open(io.BytesIO(base64.b64decode(f["jpg"]))).convert("RGB"))
        guardar = {}
        Pr, Nr, okr, s = inferir(modelo, dev, rgb, f["fov"])
        salida["tiempos_s"].append(s)
        guardar.update(ref_P=media(Pr).astype(np.float16), ref_N=media(Nr).astype(np.float16), ref_ok=media(okr))
        # control de ruido: la misma foto en JPEG q80
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "JPEG", quality=80)
        q80 = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
        Pq, Nq, okq, s = inferir(modelo, dev, q80, f["fov"])
        salida["tiempos_s"].append(s)
        guardar.update(q80_P=media(Pq).astype(np.float16), q80_N=media(Nq).astype(np.float16), q80_ok=media(okq))
        n, d = np.array(f["plano_n"]), f["plano_d"]
        piso_ref = okr & (np.abs(Pr @ n + d) < TOL_PISO_M)
        foto = dict(nombre=f["nombre"], casos=[], ruido=metricas(Pr, okr, Pq, okq, np.zeros_like(okr), piso_ref))
        log(f["nombre"], "ruido q80", {kk: round(v, 2) for kk, v in foto["ruido"].items() if isinstance(v, float)})
        for i, c in enumerate(f["casos"]):
            con_persona, exacta = pegar(rgb, persona, c["postura"], c["frac"], c["cu"], c["cv"])
            hueco = dilatar(exacta, *MARGEN)
            guardar[f"c{i}_hueco"] = media(hueco)
            variantes = {"gris": None, "telea": None, "despues": con_persona}
            x = rgb.copy()
            x[hueco] = 127
            variantes["gris"] = x
            variantes["telea"] = cv2.inpaint(np.ascontiguousarray(rgb), hueco.astype(np.uint8) * 255, 5,
                                             cv2.INPAINT_TELEA)
            for nombre, x in variantes.items():
                Pt, Nt, okt, s = inferir(modelo, dev, x, f["fov"])
                salida["tiempos_s"].append(s)
                guardar.update({f"c{i}_{nombre}_P": media(Pt).astype(np.float16),
                                f"c{i}_{nombre}_N": media(Nt).astype(np.float16), f"c{i}_{nombre}_ok": media(okt)})
                m = metricas(Pr, okr, Pt, okt, hueco, piso_ref)
                m.update(postura=c["postura"], frac=c["frac"], variante=nombre, frac_real=float(exacta.mean()), caso=i)
                foto["casos"].append(m)
                log(f["nombre"], c["postura"], c["frac"], nombre, f"{s:.1f}s",
                    {kk: round(v, 2) for kk, v in m.items() if isinstance(v, float)})
                if k == 0 and c["frac"] == 0.15:
                    vista(f"persona_{c['postura'].replace(' ', '_')}_{nombre}", x)
        np.savez_compressed(f"{SALIDA}/v2_{f['nombre']}.npz", **guardar)
        salida["fotos"].append(foto)
        json.dump(salida, open(f"{SALIDA}/metricas.json", "w"), indent=1)   # parcial, por si se corta
    salida["segundos_total"] = round(time.time() - t0, 1)
    json.dump(salida, open(f"{SALIDA}/metricas.json", "w"), indent=1)
    log("LISTO", len(salida["tiempos_s"]), "inferencias")


if __name__ == "__main__":
    main()
