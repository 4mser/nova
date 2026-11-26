"""Reconstruccion v2 desde cuadros clave. Corre en una GPU remota (Modal o Kaggle), nunca en el PC.

1. VGGT-1B con todos los cuadros clave.
2. Filtro de consistencia entre vistas: un punto se queda si su profundidad coincide con la que ven las
   camaras vecinas. Borra puntos flotantes y personas que caminan; deja lo quieto (piso, muebles,
   un paciente acostado).
3. Escala metrica con MoGe-2 en hasta 24 cuadros, usando solo pixeles consistentes.
4. Mask2Former ADE20K por cuadro (si falla, la geometria se guarda igual). El voto multivista de
   etiquetas se hace en el PC (nube_estado.py).

Requiere VGGT (facebookresearch/vggt) y MoGe (microsoft/MoGe) en sys.path. Sin dependencias de Modal ni Kaggle:
modal_escaneo.py lo importa y escanear.py lo incrusta en el kernel de Kaggle.
"""
import io
import json
import time

SEGMENTADOR = "facebook/mask2former-swin-large-ade-semantic"
LADO_VGGT = 518          # lado mayor de la entrada de VGGT (multiplo de 14)
CUADROS_ESCALA = 24      # cuadros donde MoGe-2 mide la escala metrica
VECINOS = 8              # camaras vecinas contra las que se revisa cada punto
TOL_CONSISTENCIA = 0.04  # diferencia relativa de profundidad aceptada
MIN_CONSISTENTES = 1     # vistas vecinas que deben coincidir (con 2 se perdia el 79 % de la nube con 60 cuadros)
CONF_PCT = 15            # ademas se descarta el 15 % de menor confianza de VGGT
MAX_PUNTOS = 4_000_000


def vecinos_camaras(extr, k=VECINOS, max_angulo=60.0):
    """Para cada camara, las k mas cercanas que miran en una direccion parecida. extr (S, 3, 4) camara-desde-mundo."""
    import numpy as np
    R, t = extr[:, :, :3], extr[:, :, 3]
    centros = -np.einsum("sji,sj->si", R, t)
    ejes = R[:, 2, :]                                   # eje optico en el mundo
    dist = np.linalg.norm(centros[:, None] - centros[None], axis=-1)
    cos = ejes @ ejes.T
    dist[cos < np.cos(np.radians(max_angulo))] = np.inf
    np.fill_diagonal(dist, np.inf)
    orden = np.argsort(dist, axis=1)[:, :k]
    return [[int(j) for j in fila if np.isfinite(dist[i, j])] for i, fila in enumerate(orden)]


def consistencia(prof, extr, intr, vecinos, tol=TOL_CONSISTENCIA, dispositivo="cpu"):
    """Cuenta, por pixel, cuantas camaras vecinas ven la misma profundidad.

    prof (S, h, w), extr (S, 3, 4) camara-desde-mundo, intr (S, 3, 3).
    Devuelve (consistentes, visibles), ambos (S, h, w) uint8: 'visibles' son las vecinas donde el punto
    cae dentro de la imagen y delante de la camara.
    """
    import numpy as np
    import torch
    S, h, w = prof.shape
    D = torch.as_tensor(prof, dtype=torch.float32, device=dispositivo)
    E = torch.as_tensor(extr, dtype=torch.float32, device=dispositivo)
    K = torch.as_tensor(intr, dtype=torch.float32, device=dispositivo)
    v, u = torch.meshgrid(torch.arange(h, device=dispositivo, dtype=torch.float32),
                          torch.arange(w, device=dispositivo, dtype=torch.float32), indexing="ij")
    pix = torch.stack([u, v, torch.ones_like(u)], -1).reshape(-1, 3)          # (h*w, 3)
    cons = np.zeros((S, h, w), np.uint8)
    vis = np.zeros((S, h, w), np.uint8)
    for i in range(S):
        Xc = (pix @ torch.linalg.inv(K[i]).T) * D[i].reshape(-1, 1)
        R, t = E[i, :, :3], E[i, :, 3]
        Xw = (Xc - t) @ R                                                      # R^T (Xc - t)
        ci = torch.zeros(h * w, dtype=torch.int32, device=dispositivo)
        vi = torch.zeros(h * w, dtype=torch.int32, device=dispositivo)
        for j in vecinos[i]:
            Xj = Xw @ E[j, :, :3].T + E[j, :, 3]
            z = Xj[:, 2]
            uvw = Xj @ K[j].T
            uj = torch.round(uvw[:, 0] / z.clamp(min=1e-6)).long()
            vj = torch.round(uvw[:, 1] / z.clamp(min=1e-6)).long()
            ok = (z > 1e-6) & (uj >= 0) & (uj < w) & (vj >= 0) & (vj < h)
            dj = torch.zeros_like(z)
            dj[ok] = D[j][vj[ok], uj[ok]]
            ok &= dj > 1e-6
            vi += ok.int()
            ci += (ok & ((dj - z).abs() < tol * z)).int()
        cons[i] = ci.reshape(h, w).clamp(max=255).cpu().numpy().astype(np.uint8)
        vis[i] = vi.reshape(h, w).clamp(max=255).cpu().numpy().astype(np.uint8)
    return cons, vis


def mascara_puntos(conf, cons, vis, conf_pct=CONF_PCT, min_cons=MIN_CONSISTENTES):
    """Que puntos se quedan: consistentes con >= min_cons vecinas, o sin vecinas que los vean pero con
    confianza alta (bordes del escaneo que solo vio un cuadro)."""
    import numpy as np
    alta = conf > np.percentile(conf, 60)
    base = conf > np.percentile(conf, conf_pct)
    return base & ((cons >= min_cons) | ((vis <= 1) & alta))


DA3_MODELO = "depth-anything/DA3NESTED-GIANT-LARGE-1.1"   # pose + profundidad en metros + gaussianas (CC BY-NC 4.0)


def desproyectar(prof, extr, intr):
    """prof (S, h, w), extr (S, 3, 4) camara-desde-mundo, intr (S, 3, 3) -> puntos en el mundo (S, h, w, 3)."""
    import numpy as np
    S, h, w = prof.shape
    v, u = np.mgrid[0:h, 0:w].astype(np.float64)
    pix = np.stack([u, v, np.ones_like(u)], -1).reshape(-1, 3)
    out = np.empty((S, h * w, 3), np.float32)
    for i in range(S):
        Xc = (pix @ np.linalg.inv(intr[i]).T) * prof[i].reshape(-1, 1)
        R, t = extr[i, :, :3], extr[i, :, 3]
        out[i] = (Xc - t) @ R
    return out.reshape(S, h, w, 3)


def geometria_vggt(imgs, dev, log):
    """VGGT-1B con todos los cuadros. Escala arbitraria (la pone MoGe-2 despues)."""
    import numpy as np
    import torch
    from PIL import Image
    from vggt.models.vggt import VGGT
    from vggt.utils.pose_enc import pose_encoding_to_extri_intri
    W0, H0 = imgs[0].size
    s = LADO_VGGT / max(W0, H0)
    w, h = int(round(W0 * s / 14) * 14), int(round(H0 * s / 14) * 14)
    dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
    peq = np.stack([np.asarray(im.resize((w, h), Image.BICUBIC)) for im in imgs])
    modelo = VGGT.from_pretrained("facebook/VGGT-1B").to(dev).eval()
    x = torch.from_numpy(peq).permute(0, 3, 1, 2).float().div(255).to(dev)
    with torch.no_grad(), torch.autocast("cuda", dtype=dtype):
        pred = modelo(x)
    extr, intr = pose_encoding_to_extri_intri(pred["pose_enc"], x.shape[-2:])
    out = dict(peq=peq, prof=pred["depth"][0, ..., 0].float().cpu().numpy(),
               conf=pred["depth_conf"][0].float().cpu().numpy(),
               extr=extr[0].float().cpu().numpy(), intr=intr[0].float().cpu().numpy(),
               usados=list(range(len(imgs))), metrico=False, modelo="facebook/VGGT-1B")
    del modelo, pred, x
    torch.cuda.empty_cache()
    return out


def geometria_da3(imgs, dev, log, modelo_id=DA3_MODELO):
    """Depth Anything 3 (ByteDance) con todos los cuadros: poses y profundidad ya en metros (modelo NESTED).
    Si no cabe en la GPU, reintenta con menos cuadros repartidos parejo."""
    import numpy as np
    import torch
    from depth_anything_3.api import DepthAnything3
    modelo = DepthAnything3.from_pretrained(modelo_id).to(device=dev)
    S = len(imgs)
    for n in (S, 48, 36, 24):
        if n > S:
            continue
        usados = sorted({int(i) for i in np.linspace(0, S - 1, n).round()})
        try:
            with torch.no_grad():
                pred = modelo.inference([imgs[i] for i in usados], ref_view_strategy="middle", process_res=504)
            break
        except torch.cuda.OutOfMemoryError:
            log(f"DA3 sin memoria con {n} cuadros; pruebo con menos")
            torch.cuda.empty_cache()
    else:
        raise RuntimeError("DA3 no cupo ni con 24 cuadros")
    out = dict(peq=np.asarray(pred.processed_images), prof=np.asarray(pred.depth, np.float32),
               conf=np.asarray(pred.conf, np.float32), extr=np.asarray(pred.extrinsics, np.float32)[:, :3, :4],
               intr=np.asarray(pred.intrinsics, np.float32), usados=usados, metrico=True, modelo=modelo_id)
    del modelo, pred
    torch.cuda.empty_cache()
    return out


def gaussianas_da3(imgs, carpeta, modelo_id=DA3_MODELO, max_cuadros=36):
    """Gaussian Splatting de DA3: gs_ply (para visores de splats) y un video renderizado. Opcional."""
    import numpy as np
    import torch
    from depth_anything_3.api import DepthAnything3
    modelo = DepthAnything3.from_pretrained(modelo_id).to(device=torch.device("cuda"))
    usados = sorted({int(i) for i in np.linspace(0, len(imgs) - 1, min(max_cuadros, len(imgs))).round()})
    with torch.no_grad():
        modelo.inference([imgs[i] for i in usados], ref_view_strategy="middle", process_res=504, infer_gs=True,
                         export_dir=str(carpeta), export_format="gs_ply-gs_video")
    del modelo
    torch.cuda.empty_cache()
    return usados


def reconstruir_cuadros(imgs, nombre, log=print, geometria="vggt"):
    """imgs: lista de PIL.Image RGB (cuadros clave en orden). geometria: 'vggt' o 'da3'. Devuelve (npz_bytes, info)."""
    import numpy as np
    import torch
    import torch.nn.functional as F
    from PIL import Image

    t0 = time.time()
    info = {"nombre": nombre, "errores": [], "version": 2, "geometria": geometria}
    W0, H0 = imgs[0].size
    dev = torch.device("cuda")
    gpu = torch.cuda.get_device_name(0)
    log(f"{len(imgs)} cuadros de {W0}x{H0}; geometria {geometria}; GPU {gpu}")
    info.update(tamano_original=[W0, H0], gpu=gpu)

    # 1. geometria: poses + profundidad de todos los cuadros clave
    g = geometria_da3(imgs, dev, log) if geometria == "da3" else geometria_vggt(imgs, dev, log)
    imgs = [imgs[i] for i in g["usados"]]
    peq, prof, conf, extr, intr = g["peq"], g["prof"], g["conf"], g["extr"], g["intr"]
    S, h, w = prof.shape
    info.update(cuadros=S, tamano_red=[w, h], modelo_geometria=g["modelo"],
                memoria_gb=round(torch.cuda.max_memory_allocated() / 1e9, 1))
    puntos = desproyectar(prof, extr, intr)
    log(f"geometria lista ({g['modelo']}, {S} cuadros a {w}x{h}); memoria pico GB", info["memoria_gb"])

    # 2. consistencia entre vistas
    vec = vecinos_camaras(extr)
    cons, vis = consistencia(prof, extr, intr, vec, dispositivo=dev)
    sel = mascara_puntos(conf, cons, vis) & np.isfinite(puntos).all(-1)
    info["consistencia"] = dict(vecinos_promedio=round(float(np.mean([len(v) for v in vec])), 1),
                                fraccion_conservada=round(float(sel.mean()), 3),
                                fraccion_inconsistente=round(float(((vis >= 2) & (cons < MIN_CONSISTENTES)).mean()), 3))
    log("consistencia", info["consistencia"])

    # 3. escala en metros con MoGe-2, solo en pixeles consistentes (DA3 NESTED ya entrega metros)
    razones = []
    if not g["metrico"]:
        from moge.model.v2 import MoGeModel
        moge = MoGeModel.from_pretrained("Ruicheng/moge-2-vitl-normal").to(dev).eval()
        for i in np.linspace(0, S - 1, min(CUADROS_ESCALA, S)).round().astype(int):
            xi = torch.from_numpy(np.asarray(imgs[i])).permute(2, 0, 1).float().div(255).to(dev)
            with torch.no_grad():
                out = moge.infer(xi, use_fp16=True)
            dm = torch.nan_to_num(out["depth"][None, None].float(), nan=0.0, posinf=0.0)
            dm = F.interpolate(dm, size=(h, w), mode="nearest")[0, 0].cpu().numpy()
            dv = prof[i]
            ok = (dm > 0.1) & (dv > 1e-6) & sel[i]
            if ok.sum() > 500:
                razones.append(float(np.median(dm[ok] / dv[ok])))
        del moge
        torch.cuda.empty_cache()
    else:
        razones = [1.0]
    escala = float(np.median(razones)) if razones else 1.0
    mad = float(np.median(np.abs(np.array(razones) - escala)) / escala) if len(razones) > 1 else None
    if not razones:
        info["errores"].append("MoGe-2 no dio escala: la nube queda en unidades de VGGT")
    info.update(escala=escala, escala_por_cuadro=razones, dispersion_escala=mad)
    log("escala", round(escala, 4), "dispersion (MAD relativa)", mad)

    # 4. segmentacion por cuadro (fp32, como en v1); si falla, la geometria se guarda igual
    lab = np.full((S, h, w), -1, np.int16)
    etiquetas = {}
    try:
        from transformers import AutoImageProcessor, Mask2FormerForUniversalSegmentation
        proc = AutoImageProcessor.from_pretrained(SEGMENTADOR)
        seg = Mask2FormerForUniversalSegmentation.from_pretrained(SEGMENTADOR).to(dev).eval()
        for i, img in enumerate(imgs):
            ent = proc(images=img, return_tensors="pt").to(dev)
            with torch.no_grad():
                out = seg(**ent)
            m = proc.post_process_semantic_segmentation(out, target_sizes=[(img.height, img.width)])[0]
            m = Image.fromarray(m.cpu().numpy().astype(np.int32)).resize((w, h), Image.NEAREST)
            lab[i] = np.asarray(m).astype(np.int16)
        etiquetas = {int(k): str(v) for k, v in seg.config.id2label.items()}
        del seg
        torch.cuda.empty_cache()
        piso = [k for k, v in etiquetas.items() if v == "floor"]
        if piso and (lab == piso[0]).any():
            info["piso_conservado"] = round(float(sel[lab == piso[0]].mean()), 3)
        log("segmentacion lista; fraccion del piso que sobrevive a la consistencia:", info.get("piso_conservado"))
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        info["errores"].append(f"segmentacion: {e!r}")

    # 5. nube fusionada
    idx = np.flatnonzero(sel.ravel())
    if len(idx) > MAX_PUNTOS:
        idx = np.sort(np.random.default_rng(0).choice(idx, MAX_PUNTOS, replace=False))
    extr_m = extr.copy()
    extr_m[:, :, 3] *= escala
    buf = io.BytesIO()
    np.savez_compressed(
        buf,
        puntos=(puntos.reshape(-1, 3)[idx] * escala).astype(np.float32),
        colores=peq.reshape(-1, 3)[idx],
        etiquetas=lab.reshape(-1)[idx],
        conf=conf.reshape(-1)[idx].astype(np.float16),
        consistencia=cons.reshape(-1)[idx],
        visibles=vis.reshape(-1)[idx],
        cuadro=(idx // (h * w)).astype(np.uint16),
        extrinsecos=extr_m.astype(np.float32),
        intrinsecos=intr.astype(np.float32),
        tamano=np.array([w, h]),
        nombres_clases=json.dumps(etiquetas),
        miniaturas=peq[:, ::2, ::2],
    )
    info.update(puntos=int(len(idx)), segundos=round(time.time() - t0, 1),
                modelos=[g["modelo"]] + ([] if g["metrico"] else ["Ruicheng/moge-2-vitl-normal"]) + [SEGMENTADOR])
    log("LISTO", json.dumps(info)[:600])
    return buf.getvalue(), info
