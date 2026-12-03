"""Fase 2 del modo departamento, la parte del PC: poses de cámara -> marco común del piso, y la prueba de la ronda.

Sin redes: solo geometría sobre lo que devuelve el kernel (depto/kaggle_registro.py) y el núcleo de cada foto.

Convenciones
- Pose = cámara -> mundo (4×4), cámara de OpenCV (x derecha, y abajo, z hacia adelante), como MapAnything y MoGe-2.
- Piso de una foto: n·p + d = 0 en el marco de su cámara, con n hacia arriba (hacia la cámara), así que d es la
  altura de la cámara sobre el piso (estado_mundo.marco_piso).
- Marco común (el de mapa_vivo): z arriba con z = 0 en el piso; el origen bajo la primera cámara; +y hacia donde
  mira la primera cámara y +x a su derecha. El rumbo crece al girar a la derecha (horario visto desde arriba).

La prueba de la ronda compara las poses con el giroscopio. Umbrales fijados el 26-11 con Astra ANTES de correr.
"""
import math

import numpy as np

PASE_RONDA = {
    "giro_vecinos_grados": 5.0,     # |giro entre fotos vecinas - diferencia de rumbos| en cada par
    "rango_altura_m": 0.16,         # max - min de la altura de las cámaras en el marco común
    "altura_vs_moge_m": 0.05,       # mediana de |altura en el marco común - altura del piso de MoGe-2 por foto|
    "cierre_giro_grados": 5.0,      # la última contra la primera
    "cierre_acuerdo": 0.85,         # libre/ocupado coincidente en lo que ven las dos
    "cierre_borde_p90_m": 0.49,     # tiene que mejorar al giroscopio (0,49 m el 26-11)
    "cierre_area_min_m2": 0.58,     # con al menos el área común que tuvo el giroscopio
    "centros_inconcluso_m": 0.05,   # mediana de |centro - círculo de 30 cm|: si es mayor, la traslación queda
}                                   # inconclusa (el radio es un supuesto), no reprueba
CELDA = 0.05


def envolver(a):
    """Ángulo en grados a (-180, 180]."""
    return float((a + 180.0) % 360.0 - 180.0)


def plano_a_mundo(n, d, T):
    """Plano n·p + d = 0 de la cámara -> el mismo plano en el mundo con la pose cámara->mundo T."""
    R, t = T[:3, :3], T[:3, 3]
    n_w = R @ np.asarray(n, float)
    return n_w, float(d - n_w @ t)


def angulo(u, v):
    c = float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def marco_comun(poses, pisos):
    """poses: (N, 4, 4) cámara->mundo. pisos: lista de (n, d) en el marco de cada cámara, o None si no es fiable.

    Devuelve dict con Rg (filas = ejes x, y, z del marco común en el mundo), o (origen en el mundo), la normal
    común, el ángulo de cada piso contra ella y cuántos pisos la definieron."""
    poses = np.asarray(poses, float)
    normales, offsets = [], []
    for T, p in zip(poses, pisos):
        if p is None:
            normales.append(None)
            continue
        n_w, d_w = plano_a_mundo(p[0], p[1], T)
        k = np.linalg.norm(n_w)
        normales.append(n_w / k)
        offsets.append(d_w / k)
    usados = [n for n in normales if n is not None]
    if not usados:
        raise ValueError("ninguna foto trae un piso fiable: no hay marco común")
    z = np.mean(usados, axis=0)
    z /= np.linalg.norm(z)
    d_g = float(np.median(offsets))
    c1 = poses[0][:3, 3]
    o = c1 - (z @ c1 + d_g) * z
    eje = poses[0][:3, :3] @ np.array([0.0, 0.0, 1.0])
    y = eje - (eje @ z) * z
    if np.linalg.norm(y) < 1e-6:
        raise ValueError("la primera cámara mira justo al piso: no define un rumbo")
    y /= np.linalg.norm(y)
    x = np.cross(y, z)
    return {"Rg": np.stack([x, y, z]), "o": o, "normal": z, "n_pisos": len(usados),
            "angulos_piso": [None if n is None else angulo(n, z) for n in normales]}


def a_comun(Xw, marco):
    return (np.asarray(Xw, float) - marco["o"]) @ marco["Rg"].T


def camaras_en_comun(poses, marco):
    """Por cámara: centro (x, y, altura) y rumbo (grados, 0 = la primera, positivo a la derecha)."""
    salida = []
    for T in np.asarray(poses, float):
        c = a_comun(T[:3, 3], marco)
        eje = marco["Rg"] @ (T[:3, :3] @ np.array([0.0, 0.0, 1.0]))
        salida.append({"x": float(c[0]), "y": float(c[1]), "altura": float(c[2]),
                       "rumbo": math.degrees(math.atan2(eje[0], eje[1]))})
    return salida


def foto_a_comun(Q, R, O, T, marco):
    """Puntos del marco del piso de una foto (estado_mundo: a_piso) -> marco común, pasando por su cámara y su pose."""
    P = np.asarray(Q, float) @ R + O
    Xw = P @ T[:3, :3].T + T[:3, 3]
    return a_comun(Xw, marco)


def pivote(rumbo_rel, radio=0.30):
    """Centro de la cámara que predice el modelo del giroscopio (mapa_vivo.posicion_camara)."""
    a = math.radians(rumbo_rel)
    return np.array([radio * math.sin(a), -radio + radio * math.cos(a)])


def celdas(xy, celda=CELDA):
    return set(map(tuple, np.floor(np.asarray(xy, float).reshape(-1, 2) / celda).astype(int)))


def comparar_grillas(libre_a, ocup_a, libre_b, ocup_b, celda=CELDA):
    """Dos fotos ya en el mismo marco (puntos xy de sus celdas libres y ocupadas). Mira solo lo que ven las dos:
    área común, acuerdo libre/ocupado y distancia entre bordes ocupados (mediana y p90, simétrica)."""
    from scipy.spatial import cKDTree
    la, oa, lb, ob = celdas(libre_a, celda), celdas(ocup_a, celda), celdas(libre_b, celda), celdas(ocup_b, celda)
    va, vb = la | oa, lb | ob
    ambas = va & vb
    if not ambas:
        return {"area_m2": 0.0, "acuerdo": None, "borde_mediana_m": None, "borde_p90_m": None}
    acuerdo = sum(((c in la) and (c in lb)) or ((c in oa) and (c in ob)) for c in ambas) / len(ambas)
    pa = np.array([c for c in oa if c in vb], float) * celda
    pb = np.array([c for c in ob if c in va], float) * celda
    med = p90 = None
    if len(pa) >= 5 and len(pb) >= 5:
        d = np.concatenate([cKDTree(pb).query(pa)[0], cKDTree(pa).query(pb)[0]])
        med, p90 = float(np.median(d)), float(np.percentile(d, 90))
    return {"area_m2": len(ambas) * celda * celda, "acuerdo": acuerdo, "borde_mediana_m": med, "borde_p90_m": p90}


def evaluar_ronda(camaras, rumbos, alturas_moge, grillas=None, pase=PASE_RONDA):
    """La ronda contra el giroscopio.

    camaras: salida de camaras_en_comun, en el orden de captura. rumbos: rumbo del celular por foto (grados).
    alturas_moge: altura del piso de MoGe-2 por foto (m). grillas: opcional, lista de (libre_xy, ocupado_xy) ya en
    el marco común, para el cierre por solape."""
    n = len(camaras)
    rel = [envolver(r - rumbos[0]) for r in rumbos]
    pares = []
    for i in range(n - 1):
        g = envolver(camaras[i + 1]["rumbo"] - camaras[i]["rumbo"])
        esperado = envolver(rumbos[i + 1] - rumbos[i])
        pares.append({"par": [i + 1, i + 2], "giro": g, "giro_celular": esperado, "error": envolver(g - esperado)})
    g = envolver(camaras[0]["rumbo"] - camaras[-1]["rumbo"])
    esperado = envolver(rumbos[0] - rumbos[-1])
    cierre = {"par": [n, 1], "giro": g, "giro_celular": esperado, "error": envolver(g - esperado)}
    alturas = np.array([c["altura"] for c in camaras])
    dif_moge = np.abs(alturas - np.asarray(alturas_moge, float))
    centros = np.array([[c["x"], c["y"]] for c in camaras])
    err_centros = np.linalg.norm(centros - np.array([pivote(r) for r in rel]), axis=1)
    res = {
        "pares": pares, "cierre": cierre,
        "giro_max_error": max(abs(p["error"]) for p in pares) if pares else None,
        "altura_rango_m": float(alturas.max() - alturas.min()),
        "altura_vs_moge_mediana_m": float(np.median(dif_moge)),
        "centros_vs_pivote_mediana_m": float(np.median(err_centros[1:])) if n > 1 else 0.0,
    }
    if grillas is not None:
        res["cierre_grilla"] = comparar_grillas(*grillas[-1], *grillas[0])
        res["vecinos_grilla"] = [comparar_grillas(*grillas[i], *grillas[i + 1]) for i in range(n - 1)]
    criterios = {
        "giro_vecinos": res["giro_max_error"] is not None and res["giro_max_error"] < pase["giro_vecinos_grados"],
        "rango_altura": res["altura_rango_m"] <= pase["rango_altura_m"],
        "altura_vs_moge": res["altura_vs_moge_mediana_m"] < pase["altura_vs_moge_m"],
        "cierre_giro": abs(cierre["error"]) < pase["cierre_giro_grados"],
    }
    if grillas is not None:
        c = res["cierre_grilla"]
        criterios["cierre_solape"] = (c["acuerdo"] is not None and c["borde_p90_m"] is not None
                                      and c["area_m2"] >= pase["cierre_area_min_m2"]
                                      and c["acuerdo"] >= pase["cierre_acuerdo"]
                                      and c["borde_p90_m"] < pase["cierre_borde_p90_m"])
    res["criterios"] = criterios
    res["pasa"] = all(criterios.values())
    res["traslacion"] = ("inconclusa" if res["centros_vs_pivote_mediana_m"] >= pase["centros_inconcluso_m"]
                         else "calza con el pivote")
    return res
