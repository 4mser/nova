"""Estado del mundo desde la nube de puntos de un escaneo (nube.npz de kaggle_escaneo.py). Corre en el PC.

    python nube_estado.py resultados/<nombre>

Igual que estado_mundo.py, pero sobre una nube fusionada de muchos cuadros: el piso, la grilla y las zonas
se calculan con todos los puntos, asi que el mapa cubre todo lo que recorrio el video.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

import estado_mundo as em

OBST_MIN = 0.10   # en una nube de varias vistas el piso tiene mas ruido que en una sola foto


def centros_camara(E):
    """E (S, 3, 4) camara-desde-mundo -> centros (S, 3) en el mundo."""
    return -np.einsum("sji,sj->si", E[:, :, :3], E[:, :, 3])


def arriba_camaras(E):
    """Promedio del 'arriba' de las camaras (-y en OpenCV) expresado en el mundo."""
    u = -E[:, 1, :3].mean(0)
    return u / np.linalg.norm(u)


def ajustar_piso_nube(P, cat, arriba):
    avisos = []
    suelo = cat == em.CAT["suelo"]
    if suelo.sum() >= 3000:
        r = em.ransac_plano(P[suelo], umbral=0.04)
        if r is not None and r[0] @ arriba > math.cos(math.radians(35)):
            n, d, inl = r
            rms = float(np.sqrt(np.mean((P[suelo][inl] @ n + d) ** 2)))
            return n, d, "etiquetas de piso", rms, avisos
        avisos.append("el piso etiquetado no dio un plano creible; se busca por geometria")
    cand = ~np.isin(cat, [em.CAT["persona"], em.CAT["blando"], em.CAT["elevado"]])
    Pc = P[cand]
    resto = np.ones(len(Pc), bool)
    planos = []
    for i in range(5):
        r = em.ransac_plano(Pc[resto], umbral=0.04, semilla=i)
        if r is None:
            break
        n, d, inl = r
        if inl.sum() < 0.03 * len(Pc):
            break
        if n @ arriba > math.cos(math.radians(25)):
            planos.append((d, n))
        idx = np.flatnonzero(resto)
        resto[idx[inl]] = False
    if not planos:
        raise RuntimeError("no encontre el piso en el escaneo: graba de nuevo mostrando mas piso")
    d, n = max(planos, key=lambda t: t[0])
    rms = float(np.sqrt(np.mean((Pc[np.abs(Pc @ n + d) < 0.04] @ n + d) ** 2)))
    avisos.append("piso estimado solo por geometria (sin etiqueta de piso)")
    return n, float(d), "geometria", rms, avisos


def guardar_ply(ruta, q, col):
    v = np.empty(len(q), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                ("red", "u1"), ("green", "u1"), ("blue", "u1")])
    v["x"], v["y"], v["z"] = q[:, 0], q[:, 1], q[:, 2]
    v["red"], v["green"], v["blue"] = col[:, 0], col[:, 1], col[:, 2]
    cab = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(q)}\nproperty float x\nproperty float y\n"
           "property float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
    with open(ruta, "wb") as f:
        f.write(cab.encode("ascii"))
        f.write(v.tobytes())


def hoja_cuadros(mini, ruta, por_fila=8):
    from PIL import Image
    S, h, w, _ = mini.shape
    filas = math.ceil(S / por_fila)
    hoja = Image.new("RGB", (por_fila * w, filas * h), (255, 255, 255))
    for i in range(S):
        hoja.paste(Image.fromarray(mini[i]), ((i % por_fila) * w, (i // por_fila) * h))
    if hoja.width > 1600:
        f = 1600 / hoja.width
        hoja = hoja.resize((1600, round(hoja.height * f)))
    hoja.save(ruta)


def votar_etiquetas(P, lab, voxel=0.05, min_voxeles=15):
    """Voto multivista: cada cubo de `voxel` m toma la etiqueta mas comun entre sus puntos (vienen de
    distintos cuadros), y las clases que ganan en menos de `min_voxeles` cubos pasan a -1 (sin etiqueta).
    Borra el ruido de la segmentacion por cuadro (un 'avion' o una 'pantalla CRT' en una cocina)."""
    if len(P) == 0:
        return lab
    v = np.floor(P / voxel).astype(np.int64)
    v -= v.min(0)
    dims = v.max(0) + 1
    clave_vox = (v[:, 0] * dims[1] + v[:, 1]) * dims[2] + v[:, 2]
    _, vid = np.unique(clave_vox, return_inverse=True)
    vid = vid.ravel()
    L = lab.astype(np.int64) + 1                      # -1 (sin etiqueta) -> 0
    nl = int(L.max()) + 1
    u, c = np.unique(vid * nl + L, return_counts=True)
    vox, et = u // nl, u % nl
    orden = np.lexsort((-c, vox))                      # por cubo, la etiqueta con mas puntos primero
    vo = vox[orden]
    primero = np.r_[True, vo[1:] != vo[:-1]]
    ganador = np.zeros(int(vid.max()) + 1, np.int64)
    ganador[vo[primero]] = et[orden][primero]
    raras = np.flatnonzero(np.bincount(ganador, minlength=nl) < min_voxeles)
    ganador[np.isin(ganador, raras)] = 0
    return (ganador[vid] - 1).astype(lab.dtype)


def construir_estado_nube(m, info=None):
    info = info or {}
    P = m["puntos"].astype(np.float64)
    col = m["colores"]
    lab = m["etiquetas"].astype(int)
    if "consistencia" in m:            # nube de la version 2
        lab = votar_etiquetas(P, lab)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    hay_etiquetas = bool((lab >= 0).any()) and bool(nombres)
    cat = np.zeros(len(P), np.int8)
    for k, v in nombres.items():
        cat[lab == k] = em.CAT[em.categoria(v)]
    E = m["extrinsecos"].astype(np.float64)
    centros = centros_camara(E)
    n, d, metodo, rms, avisos = ajustar_piso_nube(P, cat, arriba_camaras(E))
    R, O = em.marco_piso(n, d)
    Q = em.a_piso(P, R, O)
    h = Q[:, 2]
    camQ = em.a_piso(centros, R, O)
    alt = float(np.median(camQ[:, 2]))
    if not 0.8 <= alt <= 2.0:
        avisos.append(f"la camara anduvo a {alt:.2f} m del piso (lo normal es 1 a 1,8 m): la escala puede estar mal")
    cerca = np.hypot(Q[:, 0], Q[:, 1]) < em.RADIO_MAX

    grilla = em.Grilla(np.vstack([Q[cerca & (h < 2.0)][:, :2], camQ[:, :2]]))
    libre_pt = cerca & (np.abs(h) < em.TOL_PISO)
    if hay_etiquetas:
        libre_pt &= cat == em.CAT["suelo"]
    obst_pt = cerca & (h > OBST_MIN) & (h < em.ALTURA_OBST[1]) & (cat != em.CAT["persona"]) & (cat != em.CAT["suelo"])
    pel_pt = cerca & (cat == em.CAT["peligro"]) & (h < 2.0)
    desnivel_pt = cerca & (h < -0.15)
    pers_pt = cerca & (cat == em.CAT["persona"]) & (h < 2.0)
    ocupado = grilla.contar(Q[obst_pt][:, :2]) >= 5
    peligro = (grilla.contar(Q[pel_pt][:, :2]) >= 5) | (grilla.contar(Q[desnivel_pt][:, :2]) >= 15)
    persona = grilla.contar(Q[pers_pt][:, :2]) >= 5
    libre = grilla.contar(Q[libre_pt][:, :2]) >= 3
    # lo que tapa una persona no se vio: nunca es libre
    libre = ndimage.binary_closing(libre, np.ones((3, 3), bool)) & ~ocupado & ~peligro & ~persona
    huella = np.zeros_like(libre)
    ix, iy, ok = grilla.indices(Q[:, :2])

    # objetos: por clase, componentes conexas en la planta
    objetos = []
    if hay_etiquetas:
        for k in np.unique(lab[cerca]):
            nombre = nombres.get(int(k), str(k))
            c = em.categoria(nombre)
            if k < 0 or c in ("estructura", "persona"):
                continue
            sel = cerca & (lab == k) & (h < 2.5)
            celdas = grilla.contar(Q[sel][:, :2]) >= 5
            lbl, nc = ndimage.label(celdas, np.ones((3, 3), bool))
            if nc == 0:
                continue
            comp = np.zeros(len(P), int)
            comp[ok] = lbl[iy[ok], ix[ok]]
            for j in range(1, nc + 1):
                msk = sel & (comp == j)
                if msk.sum() < 800:
                    continue
                r = em.resumen_puntos(Q[msk])
                o = dict(id="", clase=em.limpiar(nombre), nombre=em.espanol(nombre), categoria=c,
                         firme={"suelo": True, "elevado": True, "blando": False}.get(c), **r,
                         altura_superficie_m=(round(float(np.percentile(h[msk], 75)), 2)
                                              if c in ("blando", "elevado") else None),
                         area_planta_m2=round(float((lbl == j).sum()) * em.CELDA ** 2, 2), puntos=int(msk.sum()))
                if c == "peligro":
                    o["peligro"] = em.PELIGRO[em.limpiar(nombre)]
                objetos.append(o)
        objetos.sort(key=lambda o: -o["puntos"])
        for i, o in enumerate(objetos):
            o["id"] = f"o{i + 1}"

    # paciente
    paciente = None
    lbl, nc = ndimage.label(persona, np.ones((3, 3), bool))
    if nc:
        comp = np.zeros(len(P), int)
        comp[ok] = lbl[iy[ok], ix[ok]]
        cuentas = np.bincount(comp[pers_pt], minlength=nc + 1)
        cuentas[0] = 0
        j = int(cuentas.argmax())
        msk = pers_pt & (comp == j)
        q = Q[msk]
        if len(q) >= 800:
            h5, h98 = np.percentile(q[:, 2], [5, 98])
            xy = q[:, :2] - q[:, :2].mean(0)
            eje = np.linalg.svd(xy, full_matrices=False)[2][0]
            largo = float(np.subtract(*np.percentile(xy @ eje, [98, 2])))
            postura = ("acostado" if h98 < 0.95 and largo > 0.9 else "de pie" if h98 > 1.35
                       else "sentado o agachado")
            if h5 < 0.15:
                sobre = dict(nombre="piso", categoria="suelo", firme=True, objeto=None)
            else:
                bajo_pers = ndimage.binary_dilation(lbl == j, iterations=2)
                bajo = np.zeros(len(P), bool)
                bajo[ok] = bajo_pers[iy[ok], ix[ok]]
                bajo &= ~pers_pt & (h > h5 - 0.3) & (h < h5 + 0.1) & np.isin(cat, [em.CAT["blando"],
                                                                                   em.CAT["elevado"]])
                if bajo.sum() > 50:
                    k = np.bincount(lab[bajo]).argmax()
                    nombre = nombres.get(int(k), str(k))
                    c = em.categoria(nombre)
                    sobre = dict(nombre=em.espanol(nombre), categoria=c, firme=c != "blando", objeto=None)
                else:
                    sobre = dict(nombre="algo elevado sin identificar", categoria="elevado", firme=None, objeto=None)
            paciente = dict(postura=postura, sobre=sobre, torso=[round(float(v), 2) for v in np.median(q, 0)],
                            altura_max_m=round(float(h98), 2), largo_visible_m=round(largo, 2), puntos=int(len(q)))
            if sobre["categoria"] == "suelo":
                # el piso bajo el paciente sirve solo para su propia zona; no se exporta como libre
                huella = (lbl == j) & ~ocupado & ~peligro

    # sin paciente a la vista (las personas se recortan), la zona va junto a la posicion de su gemelo, si viene
    xy_gemelo = info.get("paciente_xy")
    if paciente is None and xy_gemelo is not None:
        ref, tipo_ref = [float(v) for v in xy_gemelo[:2]], "gemelo"
        zonas, huella = em.zonas_junto_a(grilla, libre, ocupado, peligro, ref)
    else:
        ref = paciente["torso"][:2] if paciente else [float(camQ[0, 0]), float(camQ[0, 1])]
        tipo_ref = "paciente" if paciente else "camara (primer cuadro)"
        zonas = em.buscar_zonas(libre | huella, grilla, ref, peligro)
    sup = [o for o in objetos if o["categoria"] in ("suelo", "blando", "elevado")]
    otros = [o for o in objetos if o["categoria"] not in ("suelo", "blando", "elevado")]
    estado = dict(
        version=1, aviso=em.AVISO,
        fuente=dict(nombre=info.get("nombre"), tipo="escaneo de video", cuadros=info.get("cuadros"),
                    puntos=int(len(P)), modelos=info.get("modelos"), escala_metrica=info.get("escala"),
                    dispersion_escala=info.get("dispersion_escala")),
        marco=dict(descripcion="metros; x a la derecha y y hacia adelante segun el primer cuadro, z hacia arriba; "
                               "origen en el piso bajo la camara del primer cuadro",
                   altura_camara_m=round(alt, 2), metodo_piso=metodo, planitud_piso_rms_cm=round(rms * 100, 1),
                   avisos=avisos),
        piso=dict(libre_visible_m2=round(float(libre.sum()) * em.CELDA ** 2, 2),
                  ocupado_m2=round(float(ocupado.sum()) * em.CELDA ** 2, 2), celda_m=em.CELDA,
                  nota="lo que el video no vio cuenta como desconocido, nunca como libre"),
        superficies=sup[:15], objetos=otros[:15],
        peligros=[dict(id=o["id"], tipo=o["peligro"], nombre=o["nombre"], centro=o["centro"]) for o in otros
                  if o["categoria"] == "peligro"],
        paciente=paciente,
        referencia=dict(tipo=tipo_ref, xy=[round(v, 2) for v in ref]),
        vitales=dict(presion_mmHg=None, pulso_lpm=None, spo2=None,
                     fuente="sin conectar (siguiente etapa: monitor BLE 0x1810 por MQTT)"),
        candidatos_rcp=zonas)
    estado["instrucciones"] = [t.replace("(vista desde la foto)", "(vista desde el inicio del video)")
                               .replace("desde donde la sacaste", "desde donde empezaste a grabar")
                               for t in em.instrucciones(estado)]
    estado["grafo"] = em.grafo_escena(estado, camQ)
    extras = dict(grilla=grilla, libre=libre, ocupado=ocupado, peligro=peligro, persona=persona, cat=cat,
                  huella_paciente=huella)
    return estado, extras, Q, col, camQ


def procesar_nube(carpeta):
    carpeta = Path(carpeta)
    m = dict(np.load(carpeta / "nube.npz", allow_pickle=False))
    info = json.loads((carpeta / "info.json").read_text()) if (carpeta / "info.json").exists() else {}
    estado, extras, Q, col, camQ = construir_estado_nube(m, info)
    (carpeta / "estado_del_mundo.json").write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    guardar_ply(carpeta / "nube.ply", Q.astype(np.float32), col)
    em.exportar_visor(carpeta, Q, col, extras["cat"], camQ, cuadro=m.get("cuadro"), max_puntos=1_500_000)
    em.dibujar_mapa(estado, extras, carpeta, camaras=camQ)
    em.dibujar_3d(Q, col, estado, carpeta, camaras=camQ, max_puntos=250000, tam=1.3)
    figuras = [("mapa.png", "Planta del escaneo", "Planta del piso en metros con el recorrido de la camara."),
               ("cuadros.png", "Cuadros del video", "Cuadros del video que entraron a la reconstruccion. "
                                                     "La nube completa esta en nube.ply (CloudCompare o MeshLab).")]
    if "miniaturas" in m:
        hoja_cuadros(m["miniaturas"], carpeta / "cuadros.png")
    else:
        figuras = figuras[:1]
    return em.pagina(estado, carpeta, figuras=figuras, titulo="Escaneo 3D")


if __name__ == "__main__":
    print(procesar_nube(sys.argv[1] if len(sys.argv) > 1 else "."))
