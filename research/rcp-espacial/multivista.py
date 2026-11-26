"""Fase 0 del escaneo guiado: ¿se puede unir cada foto nueva a las anteriores con MapAnything + MoGe-2?

    python multivista.py subir              # arma las vistas, sube el kernel privado (CPU), espera, baja y evalua
    python multivista.py evaluar resultados/multivista_fase0    # solo las metricas, en el PC

Las vistas son la foto real de la cocina (foto A, con su FOV del EXIF) y cuadros del video que hacen de
"fotos siguientes" para no tener que sacar fotos nuevas. El escaneo real sera foto a foto: cada foto nueva se
une a las anteriores, que ya tienen su pose fija (modo incremental).

Lo que se mide (todo en el PC, sin redes):
- Residuo entre vistas: los puntos de MoGe-2 de una vista, llevados con las poses de MapAnything a otra vista,
  contra la profundidad que esa otra vista ve en el mismo pixel. Es lo que va a consumir la fase 1. Se reporta
  con y sin la correccion de escala por vista, junto con la fraccion de solape y el residuo relativo.
- Piso: el plano del piso de cada vista (estado_mundo.ajustar_piso, el mismo del nucleo de la foto) llevado al
  mundo con su pose. Si el registro esta bien, todas las vistas ven el mismo piso.
- Tiempos por etapa, para estimar cuanto demora una ronda.
"""
import argparse
import base64
import io
import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent
SLUG = "rcp-espacial-multivista"
DATASET = "benjacampos/rcp-espacial-multivista-fotos"   # privado; aparte del de escanear.py (VGGT en cola)
LADO_MAX = 1024

# criterio de pase, fijado antes de correr
PASE = {"mediana_m": 0.05, "solape_min": 0.10, "angulo_piso_grados": 2.0, "altura_m": 0.05,
        "min_correspondencias": 15}   # foto A contra cuadros del video da solo 17 a 28 (otra camara, hora y luz)

FOTO_A = RAIZ / "trabajo" / "20261123_102256" / "foto.jpg"     # ya normalizada por correr.py (1024 px, sin EXIF)
FOV_FOTO_A = 58.88                                               # resultados/20261123_102256/info.json
VIDEO = RAIZ / "videos" / "20261123_100752.mp4"
# vista: 0 = foto A; 1-3 cocina avanzando hacia el refrigerador; 4-6 dormitorio girando en el lugar
CUADROS_FASE0 = [240, 330, 419, 1637, 1675, 1697]
GRUPOS_FASE0 = [
    ("cocina_1", [0, 1], "completo", None),               # foto A + la siguiente
    ("cocina_2", [0, 1, 2], "incremental", "cocina_1"),   # la tercera, con las dos anteriores fijas
    ("cocina_3", [0, 1, 2, 3], "incremental", "cocina_2"),
    ("cocina_todo", [0, 1, 2, 3], "completo", None),      # referencia: todas juntas de una vez
    ("dormitorio_1", [4, 5], "completo", None),           # giro en el lugar, ~40 % de solape
    ("dormitorio_2", [4, 5, 6], "incremental", "dormitorio_1"),
    ("dormitorio_salto", [4, 6], "completo", None),       # giro grande, ~25 % de solape
    ("cocina_1_img", [0, 1], "solo_imagen", None),        # sin la profundidad de MoGe-2: cuanto aporta
    ("dormitorio_1_img", [4, 5], "solo_imagen", None),
]
CADENAS = [("cocina_3", "cocina_todo")]                    # cadena foto a foto contra todo junto


# ---------------------------------------------------------------- geometria

def intrinsecos_px(intr_norm, ancho, alto):
    """MoGe-2 da los intrinsecos divididos por el ancho (fila 0) y el alto (fila 1)."""
    return np.asarray(intr_norm, float) * np.array([[ancho], [alto], [1.0]])


def residuo(P_i, val_i, T_i, P_j, val_j, T_j, K_j, escala_i=1.0, escala_j=1.0, paso=2):
    """Puntos de la vista i (marco de su camara) llevados a la camara j y comparados con la profundidad que ve j.

    T_* son camara->mundo (4, 4); K_j en pixeles para la resolucion de P_j. r > 0: el punto queda detras de lo que
    ve j (puede ser oclusion); r < 0: queda delante (contradice lo que ve j)."""
    X = P_i[::paso, ::paso][val_i[::paso, ::paso]].astype(np.float64) * escala_i
    n = len(X)
    Xw = X @ T_i[:3, :3].T + T_i[:3, 3]
    Xj = (Xw - T_j[:3, 3]) @ T_j[:3, :3]
    z = Xj[:, 2]
    alto, ancho = P_j.shape[:2]
    delante = z > 0.05
    zs = np.where(delante, z, 1.0)
    col = np.floor(K_j[0, 0] * Xj[:, 0] / zs + K_j[0, 2]).astype(np.int64)
    fila = np.floor(K_j[1, 1] * Xj[:, 1] / zs + K_j[1, 2]).astype(np.int64)
    ok = delante & (col >= 0) & (col < ancho) & (fila >= 0) & (fila < alto)
    ok[ok] = val_j[fila[ok], col[ok]]
    D = P_j[fila[ok], col[ok], 2].astype(np.float64) * escala_j
    ok[ok] = np.isfinite(D) & (D > 0)
    D = P_j[fila[ok], col[ok], 2].astype(np.float64) * escala_j
    r = z[ok] - D
    m = int(ok.sum())
    if m == 0:
        return {"solape": 0.0, "n": 0, "mediana_abs": None, "p80_abs": None, "mediana_rel": None,
                "frac_5cm": None, "mediana_signo": None}
    a = np.abs(r)
    return {"solape": round(m / max(n, 1), 4), "n": m, "mediana_abs": float(np.median(a)),
            "p80_abs": float(np.percentile(a, 80)), "mediana_rel": float(np.median(a / D)),
            "frac_5cm": float(np.mean(a < 0.05)), "mediana_signo": float(np.median(r))}


def correspondencias(rgb_i, rgb_j, max_puntos=4000, razon=0.75):
    """SIFT + prueba de razon de Lowe + RANSAC de la matriz fundamental. No usa nuestras poses, asi que sirve de
    juez independiente. Devuelve (uv_i, uv_j) en coordenadas de OpenCV (centro del pixel en enteros)."""
    import cv2
    sift = cv2.SIFT_create(nfeatures=max_puntos)
    gris = lambda x: cv2.cvtColor(np.ascontiguousarray(x), cv2.COLOR_RGB2GRAY)
    kp_i, des_i = sift.detectAndCompute(gris(rgb_i), None)
    kp_j, des_j = sift.detectAndCompute(gris(rgb_j), None)
    vacio = np.zeros((0, 2))
    if des_i is None or des_j is None or len(kp_i) < 2 or len(kp_j) < 2:
        return vacio, vacio
    pares = cv2.BFMatcher(cv2.NORM_L2).knnMatch(des_i, des_j, k=2)
    buenos = [m for m, n in (p for p in pares if len(p) == 2) if m.distance < razon * n.distance]
    if len(buenos) < 8:
        return vacio, vacio
    uv_i = np.float64([kp_i[m.queryIdx].pt for m in buenos])
    uv_j = np.float64([kp_j[m.trainIdx].pt for m in buenos])
    _, inl = cv2.findFundamentalMat(uv_i, uv_j, cv2.FM_RANSAC, 2.0, 0.999)
    if inl is None:
        return vacio, vacio
    inl = inl.ravel().astype(bool)
    return uv_i[inl], uv_j[inl]


def distancia_correspondencias(P_i, val_i, T_i, P_j, val_j, T_j, K_j, uv_i, uv_j, escala_i=1.0, escala_j=1.0):
    """Para cada par de pixeles que muestran lo mismo en las dos fotos: distancia en el mundo entre el punto 3D de
    cada foto (m) y error de reproyeccion del punto de i en la foto j (px). Ve los deslizamientos paralelos a las
    paredes que el residuo de profundidad no ve."""
    def muestrear(P, val, uv):
        c, f = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
        ok = (c >= 0) & (c < P.shape[1]) & (f >= 0) & (f < P.shape[0])
        X = np.full((len(uv), 3), np.nan)
        ok[ok] = val[f[ok], c[ok]]
        X[ok] = P[f[ok], c[ok]]
        return X, ok & np.isfinite(X).all(-1)
    Xi, oki = muestrear(P_i, val_i, uv_i)
    Xj, okj = muestrear(P_j, val_j, uv_j)
    ok = oki & okj
    if ok.sum() == 0:
        return {"n": 0, "mediana_m": None, "p80_m": None, "frac_5cm": None, "mediana_px": None}
    Wi = (Xi[ok] * escala_i) @ T_i[:3, :3].T + T_i[:3, 3]
    Wj = (Xj[ok] * escala_j) @ T_j[:3, :3].T + T_j[:3, 3]
    d = np.linalg.norm(Wi - Wj, axis=1)
    Ci = (Wi - T_j[:3, 3]) @ T_j[:3, :3]
    z = np.where(Ci[:, 2] > 1e-6, Ci[:, 2], np.nan)
    proy = np.stack([K_j[0, 0] * Ci[:, 0] / z + K_j[0, 2], K_j[1, 1] * Ci[:, 1] / z + K_j[1, 2]], -1) - 0.5
    px = np.linalg.norm(proy - uv_j[ok], axis=1)
    return {"n": int(ok.sum()), "mediana_m": float(np.median(d)), "p80_m": float(np.percentile(d, 80)),
            "frac_5cm": float(np.mean(d < 0.05)), "mediana_px": float(np.nanmedian(px))}


def plano_a_mundo(n, d, T):
    """Plano n.p + d = 0 en el marco de la camara -> mismo plano en el mundo con la pose camara->mundo T."""
    R, t = T[:3, :3], T[:3, 3]
    n_w = R @ n
    return n_w, float(d - n_w @ t)


def angulo_rot(R):
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2))))


def alinear_incremental(poses_in, poses_out):
    """Paso incremental: las vistas fijas (todas menos la ultima) entraron con pose; MapAnything puede devolver todo
    en otro marco. Lleva la vista nueva al marco de las fijas con G = in_0 . out_0^-1 y mide cuanto se movieron
    las fijas (deriva)."""
    G = poses_in[0] @ np.linalg.inv(poses_out[0])
    poses = poses_in.astype(np.float64).copy()
    poses[-1] = G @ poses_out[-1]
    tras, rot = 0.0, 0.0
    for k in range(len(poses_in) - 1):
        movida = G @ poses_out[k]
        tras = max(tras, float(np.linalg.norm(movida[:3, 3] - poses_in[k][:3, 3])))
        rot = max(rot, angulo_rot(movida[:3, :3].T @ poses_in[k][:3, :3]))
    return poses, {"traslacion_m": tras, "rotacion_grados": rot}


def poses_de_grupo(reg, nombre, modo):
    if modo == "incremental":
        return alinear_incremental(reg[f"{nombre}_poses_in"], reg[f"{nombre}_poses"])
    return reg[f"{nombre}_poses"].astype(np.float64), None


def piso_de_vista(m):
    """El piso de una vista con la funcion del nucleo (mismas entradas que estado_mundo.construir_estado)."""
    import estado_mundo as em
    P = m["puntos"].astype(np.float64)
    N = m["normales"].astype(np.float64)
    valido = m["valido"] & np.isfinite(P).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    lab = m["etiquetas"].astype(int)
    cat = np.zeros(lab.shape, np.int8)
    for k, v in nombres.items():
        cat[lab == k] = em.CAT[em.categoria(v)]
    hay_normales = bool(np.mean(np.abs(N[valido]).sum(-1) > 0.5) > 0.5)
    try:
        n, d, metodo, rms, _ = em.ajustar_piso(P, N, cat, valido, hay_normales)
    except RuntimeError:
        return None
    return {"n": n, "d": float(d), "altura": float(d), "metodo": metodo, "rms": rms}


def sin_bordes(m):
    from comparar_foto import mascara_bordes
    z = m["puntos"][..., 2]
    v = m["valido"] & np.isfinite(m["puntos"]).all(-1) & (z > 0)
    return v & mascara_bordes(np.where(v, z, np.inf))


# ---------------------------------------------------------------- evaluacion

def escala_por_vista(reg, nombre):
    """Profundidad que devolvio MapAnything / profundidad de MoGe-2 que entro (mediana, por vista)."""
    out, ent, mask = reg[f"{nombre}_depth"], reg[f"{nombre}_depth_in"], reg[f"{nombre}_mask"]
    escalas = []
    for o, e, mk in zip(out, ent, mask):
        ok = mk & (e > 0) & (o > 0) & np.isfinite(o)
        escalas.append(float(np.median(o[ok] / e[ok])) if ok.any() else float("nan"))
    return escalas


def evaluar_datos(vistas, reg, grupos, tiempos_ma):
    pisos = [piso_de_vista(m) for m in vistas]
    validos = [sin_bordes(m) for m in vistas]
    Ks = [intrinsecos_px(m["intrinsecos"], m["puntos"].shape[1], m["puntos"].shape[0]) for m in vistas]
    res = {"criterio": PASE, "pisos": [None if p is None else {k: p[k] for k in ("altura", "metodo", "rms")}
                                       for p in pisos], "grupos": {}}
    sift = {}   # correspondencias por par de vistas; no dependen del grupo
    for nombre, idx, modo, fuente in grupos:
        if f"{nombre}_poses" not in reg:
            res["grupos"][nombre] = {"modo": modo, "vistas": idx, "pasa": None, "motivos": ["no corrio"]}
            continue
        poses, deriva = poses_de_grupo(reg, nombre, modo)
        escalas = escala_por_vista(reg, nombre)
        f_out, f_in = reg[f"{nombre}_intr"][:, 0, 0], reg[f"{nombre}_intr_in"][:, 0, 0]
        g = {"modo": modo, "vistas": idx, "fuente": fuente, "segundos": tiempos_ma.get(nombre, {}).get("segundos"),
             "escalas": escalas, "focal_salida_sobre_entrada": [float(a / b) for a, b in zip(f_out, f_in)],
             "deriva_fijas": deriva, "pares": [], "correspondencias": [], "pisos": [], "motivos": []}
        # en el modo incremental importa la foto nueva contra cada una de las fijas
        if modo == "incremental":
            pares = [(len(idx) - 1, k) for k in range(len(idx) - 1)]
        else:
            pares = list(itertools.combinations(range(len(idx)), 2))
        Pma = reg[f"{nombre}_pts_cam"].astype(np.float32)
        Mma = reg[f"{nombre}_mask"]
        Kma = reg[f"{nombre}_intr"].astype(np.float64)
        for a, b in pares:
            for de, a_ in ((a, b), (b, a)):
                i, j = idx[de], idx[a_]
                fila = {"de": i, "a": j,
                        "moge": residuo(vistas[i]["puntos"], validos[i], poses[de], vistas[j]["puntos"], validos[j],
                                        poses[a_], Ks[j]),
                        "moge_escalado": residuo(vistas[i]["puntos"], validos[i], poses[de], vistas[j]["puntos"],
                                                 validos[j], poses[a_], Ks[j], escalas[de], escalas[a_]),
                        "propio": residuo(Pma[de], Mma[de], poses[de], Pma[a_], Mma[a_], poses[a_], Kma[a_])}
                g["pares"].append(fila)
            i, j = idx[a], idx[b]
            if (i, j) not in sift:
                sift[(i, j)] = correspondencias(vistas[i]["rgb"], vistas[j]["rgb"])
            c = distancia_correspondencias(vistas[i]["puntos"], validos[i], poses[a], vistas[j]["puntos"], validos[j],
                                           poses[b], Ks[j], *sift[(i, j)], escalas[a], escalas[b])
            g["correspondencias"].append({"vistas": [i, j], **c})
            pi, pj = pisos[idx[a]], pisos[idx[b]]
            if pi is not None and pj is not None:
                ni, di = plano_a_mundo(pi["n"] * 1.0, pi["d"] * escalas[a], poses[a])
                nj, dj = plano_a_mundo(pj["n"] * 1.0, pj["d"] * escalas[b], poses[b])
                ang = math.degrees(math.acos(max(-1.0, min(1.0, float(ni @ nj)))))
                # altura de la camara b medida contra el piso que vio a, comparada con la que mide b de su piso
                h_b = float(ni @ poses[b][:3, 3] + di)
                g["pisos"].append({"vistas": [idx[a], idx[b]], "angulo": ang, "dif_altura": h_b - pj["d"] * escalas[b],
                                   "dif_plano": float(abs(di - dj))})
        g["pasa"] = veredicto_grupo(g) if modo != "solo_imagen" else None
        res["grupos"][nombre] = g
    for cadena, todo in CADENAS:
        if cadena in res["grupos"] and todo in res["grupos"] and f"{cadena}_poses" in reg and f"{todo}_poses" in reg:
            pc, _ = poses_de_grupo(reg, cadena, "incremental")
            pt, _ = poses_de_grupo(reg, todo, "completo")
            G = pc[0] @ np.linalg.inv(pt[0])
            dif = [float(np.linalg.norm((G @ b)[:3, 3] - a[:3, 3])) for a, b in zip(pc, pt)]
            res.setdefault("cadena_vs_todo", {})[cadena] = {"contra": todo, "dif_centros_m": dif}
    evaluados = [g["pasa"] for g in res["grupos"].values() if g.get("pasa") is not None]
    res["pasa_fase0"] = bool(evaluados) and all(evaluados)
    return res


def veredicto_grupo(g):
    medibles = [p for p in g["pares"] if p["moge_escalado"]["solape"] >= PASE["solape_min"]]
    if not medibles:
        g["motivos"].append("ningun par con solape suficiente para medir")
        return None
    ok = True
    for p in medibles:
        r = p["moge_escalado"]["mediana_abs"]
        if r >= PASE["mediana_m"]:
            ok = False
            g["motivos"].append(f"vista {p['de']} -> {p['a']}: residuo {r * 100:.1f} cm")
    for c in g["correspondencias"]:
        if c["n"] < PASE["min_correspondencias"]:
            g["motivos"].append(f"vistas {c['vistas']}: solo {c['n']} correspondencias SIFT, no cuentan")
        elif c["mediana_m"] >= PASE["mediana_m"]:
            ok = False
            g["motivos"].append(f"vistas {c['vistas']}: el mismo punto cae a {c['mediana_m'] * 100:.1f} cm")
    for p in g["pisos"]:
        if p["angulo"] >= PASE["angulo_piso_grados"] or abs(p["dif_altura"]) >= PASE["altura_m"]:
            ok = False
            g["motivos"].append(f"piso {p['vistas']}: {p['angulo']:.1f} grados, altura {p['dif_altura'] * 100:+.1f} cm")
    return ok


# ---------------------------------------------------------------- Kaggle

def cuadro_jpg(video, indice, lado_max=LADO_MAX):
    import cv2
    from PIL import Image
    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, indice)
    ok, f = cap.read()
    cap.release()
    if not ok:
        raise RuntimeError(f"no pude leer el cuadro {indice} de {video}")
    img = Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    if max(img.size) > lado_max:
        k = lado_max / max(img.size)
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def generar_kernel(fotos_jpg, fovs, nombre, grupos, destino=None, dataset=None):
    """Con `dataset`, las fotos van en ese dataset privado y no en el script (Kaggle rechazo un script de 1,2 MB
    con siete fotos; el de una foto, 231 KB, si pasa)."""
    import re
    codigo = (RAIZ / "kaggle_multivista.py").read_text(encoding="utf-8")
    b64 = None if dataset else [base64.b64encode(f).decode() for f in fotos_jpg]
    reemplazos = {"CUADROS_B64": b64, "FOV_X": fovs, "NOMBRE": nombre, "GRUPOS": [list(g) for g in grupos]}
    for k, v in reemplazos.items():
        codigo, n = re.subn(rf"^{k} = .*$", lambda _m: f"{k} = {v!r}", codigo, count=1, flags=re.M)
        assert n == 1, k
    d = Path(destino) if destino else RAIZ / "trabajo" / "kernel_multivista"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kaggle_multivista.py").write_text(codigo, encoding="utf-8")
    import correr
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="kaggle_multivista.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=False, enable_tpu=False, enable_internet=True,
                dataset_sources=[dataset] if dataset else [], competition_sources=[], kernel_sources=[],
                model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return d


def kaggle(*args):
    """Como correr.kaggle pero leyendo en UTF-8: las barras de progreso de `datasets create` no son cp1252."""
    import os
    import subprocess
    return subprocess.run([sys.executable, "-m", "kaggle.cli", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def dataset_igual(fotos_jpg):
    r = kaggle("datasets", "files", DATASET, "--csv")
    if r.returncode != 0:
        return False
    remotos = {}
    for linea in r.stdout.splitlines():
        partes = linea.split(",")
        if len(partes) >= 2 and partes[0].startswith("vista_") and partes[1].isdigit():
            remotos[partes[0]] = int(partes[1])
    return remotos == {f"vista_{k:02d}.jpg": len(f) for k, f in enumerate(fotos_jpg)}


def subir_dataset(fotos_jpg, mensaje):
    """Dataset privado (kaggle datasets create sin --public) con vista_00.jpg, vista_01.jpg..."""
    import shutil
    import time
    if dataset_igual(fotos_jpg):
        print("el dataset ya tiene estas fotos; no se vuelve a subir")
        return
    d = RAIZ / "trabajo" / "dataset_multivista"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    for k, f in enumerate(fotos_jpg):
        (d / f"vista_{k:02d}.jpg").write_bytes(f)
    (d / "dataset-metadata.json").write_text(json.dumps(
        {"title": DATASET.split("/")[1], "id": DATASET, "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
    st = kaggle("datasets", "status", DATASET)
    if st.returncode == 0 and "ready" in (st.stdout + st.stderr).lower():
        r = kaggle("datasets", "version", "-p", str(d), "-m", mensaje, "-r", "skip")
    else:
        r = kaggle("datasets", "create", "-p", str(d), "-r", "skip")
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el dataset")
    t0 = time.time()
    time.sleep(10)
    while time.time() - t0 < 300:
        if "ready" in (kaggle("datasets", "status", DATASET).stdout or "").lower():
            print(f"dataset listo en {time.time() - t0:.0f} s")
            return
        time.sleep(10)
    sys.exit("el dataset no quedo listo en 5 min")


def subir(nombre="multivista_fase0", max_min=90):
    import correr
    fotos = [FOTO_A.read_bytes()] + [cuadro_jpg(VIDEO, k) for k in CUADROS_FASE0]
    fovs = [FOV_FOTO_A] + [None] * len(CUADROS_FASE0)
    print(f"{len(fotos)} vistas, {sum(map(len, fotos)) // 1024} KB")
    subir_dataset(fotos, nombre)
    d = generar_kernel(fotos, fovs, nombre, GRUPOS_FASE0, dataset=DATASET)
    r = kaggle("kernels", "push", "-p", str(d))   # sin --accelerator: CPU
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    ok = correr.esperar(max_min=max_min, slug=SLUG)
    destino = correr.bajar(nombre, slug=SLUG)
    if not ok:
        correr.mostrar_log(destino)
        sys.exit("FALLO o TIEMPO AGOTADO: arriba esta el final del log")
    return destino


def cargar(carpeta):
    carpeta = Path(carpeta)
    info = json.loads((carpeta / "info.json").read_text(encoding="utf-8"))
    vistas, i = [], 0
    while (carpeta / f"vista_{i}" / "mapas.npz").exists():
        vistas.append(dict(np.load(carpeta / f"vista_{i}" / "mapas.npz", allow_pickle=False)))
        i += 1
    reg = dict(np.load(carpeta / "registro.npz")) if (carpeta / "registro.npz").exists() else {}
    return vistas, reg, info


def cm(x):
    return "  -  " if x is None else f"{x * 100:5.1f}"


def informe(res, info):
    t = info.get("tiempos", {})
    print("\n=== Tiempos (s) ===")
    for k, v in t.items():
        print(f"  {k:28s} {v:7.1f}")
    for nombre, g in info.get("mapanything", {}).get("grupos", {}).items():
        print(f"  MapAnything {nombre:16s} {g['segundos']:7.1f}  ({len(g['vistas'])} vistas)")
    print("\n=== Piso por vista ===")
    for i, p in enumerate(res["pisos"]):
        print(f"  vista {i}: " + ("sin piso" if p is None else
                                 f"camara a {p['altura']:.2f} m ({p['metodo']}, rms {p['rms'] * 100:.1f} cm)"))
    print("\n=== Grupos === (residuo en cm: mediana |r|; solape en %)")
    for nombre, g in res["grupos"].items():
        estado = {True: "PASA", False: "NO PASA", None: "-"}[g.get("pasa")]
        print(f"\n  {nombre} [{g['modo']}] vistas {g['vistas']}: {estado}")
        if "escalas" not in g:
            print("    ", g["motivos"])
            continue
        print("    escala MapAnything/MoGe por vista:", [round(s, 3) for s in g["escalas"]],
              " focal salida/entrada:", [round(f, 3) for f in g["focal_salida_sobre_entrada"]])
        if g["deriva_fijas"]:
            print(f"    deriva de las fotos fijas: {g['deriva_fijas']['traslacion_m'] * 100:.1f} cm, "
                  f"{g['deriva_fijas']['rotacion_grados']:.2f} grados")
        for p in g["pares"]:
            m, s, pr = p["moge"], p["moge_escalado"], p["propio"]
            print(f"    {p['de']}->{p['a']}: solape {m['solape'] * 100:4.0f}%  moge {cm(m['mediana_abs'])}  "
                  f"escalado {cm(s['mediana_abs'])} (rel {0 if s['mediana_rel'] is None else s['mediana_rel'] * 100:.1f}%,"
                  f" <5cm {0 if s['frac_5cm'] is None else s['frac_5cm'] * 100:.0f}%)  propio MA {cm(pr['mediana_abs'])}")
        for c in g["correspondencias"]:
            if c["n"]:
                print(f"    SIFT {c['vistas']}: {c['n']} pares, mismo punto a {cm(c['mediana_m'])} cm "
                      f"(p80 {cm(c['p80_m'])}), reproyeccion {c['mediana_px']:.1f} px")
            else:
                print(f"    SIFT {c['vistas']}: sin correspondencias")
        for p in g["pisos"]:
            print(f"    piso {p['vistas']}: {p['angulo']:.2f} grados, altura {p['dif_altura'] * 100:+.1f} cm")
        for mot in g["motivos"]:
            print("    !", mot)
    for cadena, c in res.get("cadena_vs_todo", {}).items():
        print(f"\n  {cadena} vs {c['contra']}: centros de camara a " +
              ", ".join(f"{d * 100:.1f}" for d in c["dif_centros_m"]) + " cm")
    print("\nFASE 0:", "PASA" if res["pasa_fase0"] else "NO PASA")


def evaluar(carpeta):
    vistas, reg, info = cargar(carpeta)
    tiempos_ma = info.get("mapanything", {}).get("grupos", {})
    grupos = [tuple(g) for g in GRUPOS_FASE0]
    res = evaluar_datos(vistas, reg, grupos, tiempos_ma)
    (Path(carpeta) / "fase0.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    informe(res, info)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("subir")
    e = sub.add_parser("evaluar")
    e.add_argument("carpeta")
    a = ap.parse_args()
    sys.path.insert(0, str(RAIZ))
    if a.cmd == "subir":
        evaluar(subir())
    else:
        evaluar(a.carpeta)


if __name__ == "__main__":
    main()
