"""Prueba del relleno para MoGe-2 (corre en Kaggle, CPU; nunca en el PC).

Pregunta: si a MoGe-2 se le pasa la foto con las personas tapadas, ¿cuánto cambia la geometría del resto?
Para cada foto real (sin personas) se pega una silueta sintética de persona, se rellena con gris 127 o con
Telea (OpenCV, clásico, sin red) y se compara contra la misma foto sin hueco, que hace de verdad.

experimentos/prueba_relleno.py reemplaza DATOS_B64 antes de subir el script.
Salida: /kaggle/working/metricas.json y unas vistas previas en PNG.
"""
import base64
import io
import json
import os
import subprocess
import sys
import time

DATOS_B64 = None  # @@DATOS@@

MOGE_REPO = "https://github.com/microsoft/MoGe.git"
MOGE_COMMIT = "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"  # el mismo de kaggle_modelos.py
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
MOGE_PESOS = "Ruicheng/moge-2-vitl-normal"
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
    ok = out["mask"].cpu().numpy().astype(bool) & np.isfinite(P).all(-1)
    return P, ok, time.time() - t


def silueta(H, W, postura, frac, cu, cv):
    """Máscara booleana de una persona sintética que ocupa ~frac del área de la imagen.
    De pie: (cu, cv) son los pies. Acostada: (cu, cv) es el centro del cuerpo."""
    import numpy as np
    v, u = np.mgrid[0:H, 0:W]
    m = np.zeros((H, W), bool)
    if postura == "de pie":
        alto = np.sqrt(frac * H * W / 0.24)          # área ≈ 0,24 · alto²
        ancho = 0.30 * alto
        top = cv - alto
        cabeza = ((u - cu) / (0.09 * alto)) ** 2 + ((v - (top + 0.08 * alto)) / (0.08 * alto)) ** 2 <= 1
        torso = (np.abs(u - cu) <= ancho / 2) & (v >= top + 0.15 * alto) & (v <= top + 0.55 * alto)
        piernas = (np.abs(np.abs(u - cu) - 0.09 * alto) <= 0.065 * alto) & (v > top + 0.55 * alto) & (v <= cv)
        m = cabeza | torso | piernas
    else:
        largo = np.sqrt(frac * H * W / 0.26)        # cápsula horizontal de grosor 0,3 · largo
        grosor = 0.30 * largo
        dx = np.clip(np.abs(u - cu) - (largo - grosor) / 2, 0, None)
        m = dx ** 2 + (v - cv) ** 2 <= (grosor / 2) ** 2
    return m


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
    import numpy as np
    anillo = dilatar(hueco, ANILLO_PX, ANILLO_PX) & ~hueco
    fuera = ~hueco & okr
    comun = fuera & okt
    resto = comun & ~anillo
    zr, zt = Pr[..., 2], Pt[..., 2]
    dz = np.abs(zt - zr)
    m = dict(
        p95_dz_resto_cm=float(np.percentile(dz[resto], 95) * 100),
        p95_dz_anillo_cm=float(np.percentile(dz[anillo & comun], 95) * 100) if (anillo & comun).any() else None,
        mediana_dz_resto_cm=float(np.median(dz[resto]) * 100),
        escala=float(np.median(zt[resto] / zr[resto])),
        cobertura_perdida_pp=float(100 * (fuera & ~okt).sum() / max(fuera.sum(), 1)),
        px_hueco=int(hueco.sum()), px_resto=int(resto.sum()))
    piso = piso_ref & resto
    if piso.sum() > 2000:
        nr, dr = plano(Pr[piso])
        nt, dt = plano(Pt[piso])
        m.update(piso_px=int(piso.sum()), giro_piso_grados=float(np.degrees(np.arccos(min(1.0, abs(nr @ nt))))),
                 altura_camara_ref_m=float(dr), altura_camara_m=float(dt), dif_altura_cm=float((dt - dr) * 100))
    else:
        m.update(piso_px=int(piso.sum()))
    return m


def vista(nombre, img, escala=4):
    from PIL import Image
    Image.fromarray(img).resize((img.shape[1] // escala, img.shape[0] // escala)).save(f"{SALIDA}/{nombre}.png")


def main():
    import cv2
    import numpy as np
    from PIL import Image
    datos = json.loads(base64.b64decode(DATOS_B64))
    modelo, dev = cargar_moge()
    salida = dict(fotos=[], tiempos_s=[], dispositivo=str(dev))
    for k, f in enumerate(datos["fotos"]):
        rgb = np.asarray(Image.open(io.BytesIO(base64.b64decode(f["jpg"]))).convert("RGB"))
        H, W = rgb.shape[:2]
        Pr, okr, s = inferir(modelo, dev, rgb, f["fov"])
        salida["tiempos_s"].append(s)
        n, d = np.array(f["plano_n"]), f["plano_d"]
        piso_ref = okr & (np.abs(Pr @ n + d) < TOL_PISO_M)
        log(f["nombre"], "referencia", f"{s:.1f}s", "piso px", int(piso_ref.sum()))
        foto = dict(nombre=f["nombre"], piso_ref_px=int(piso_ref.sum()), casos=[])
        for c in f["casos"]:
            m_exacta = silueta(H, W, c["postura"], c["frac"], c["cu"], c["cv"])
            # margen de 4×3 px sobre la máscara exacta (en producción, kaggle_modelos.py usa 8×6: ~3 px a 384×384)
            hueco = dilatar(m_exacta, 4, 3)
            for relleno in ("gris", "telea"):
                x = rgb.copy()
                if relleno == "gris":
                    x[hueco] = 127
                else:
                    x = cv2.inpaint(np.ascontiguousarray(rgb), hueco.astype(np.uint8) * 255, 5, cv2.INPAINT_TELEA)
                Pt, okt, s = inferir(modelo, dev, x, f["fov"])
                salida["tiempos_s"].append(s)
                m = metricas(Pr, okr, Pt, okt, hueco, piso_ref)
                m.update(postura=c["postura"], frac=c["frac"], relleno=relleno,
                         frac_real=float(m_exacta.mean()))
                foto["casos"].append(m)
                log(f["nombre"], c["postura"], c["frac"], relleno, f"{s:.1f}s",
                    {kk: round(v, 2) for kk, v in m.items() if isinstance(v, float)})
                if k == 0 and c["frac"] == 0.15:
                    vista(f"vista_{c['postura'].replace(' ', '_')}_{relleno}", x)
                    dz = np.abs(Pt[..., 2] - Pr[..., 2])
                    dz[~(okr & okt)] = 0
                    vista(f"dz_{c['postura'].replace(' ', '_')}_{relleno}",
                          (np.clip(dz / 0.10, 0, 1) * 255).astype(np.uint8))
        salida["fotos"].append(foto)
        json.dump(salida, open(f"{SALIDA}/metricas.json", "w"), indent=1)   # parcial, por si se corta
    salida["segundos_total"] = round(time.time() - t0, 1)
    json.dump(salida, open(f"{SALIDA}/metricas.json", "w"), indent=1)
    log("LISTO", len(salida["tiempos_s"]), "inferencias")


if __name__ == "__main__":
    main()
