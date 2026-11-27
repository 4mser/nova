"""Fase 5 del modo departamento: validar el grafo contra la huincha (YAML) o contra la verdad de terreno.

    python -m depto.validar trabajo/depto/manifiesto.csv --nombre depto_X --huincha medidas.yaml
    python -m depto.validar trabajo/hypersim/hs_050_003/manifiesto.csv --nombre hs_050_003 --hypersim ai_050_003

Criterio para aprobar (la tarea del 26-11):
- Ninguna zona de RCP cae sobre un mueble medido ni sobre la caja de prueba (área de choque 0).
- El error de escala es menor al 3 %: la mediana de modelo / huincha en las distancias, menos 1.

YAML de la huincha (las alturas y distancias de la guía de captura, docs/captura_depto.md):

    medidas:
      - {tipo: altura_camara, pieza: cocina, punto: A, valor_m: 1.41}
      - {tipo: distancia_puntos, pieza: cocina, a: A, b: B, valor_m: 0.80}
    muebles:            # opcional: rectángulos en planta, en el marco común, de muebles medidos
      - {nombre: mesa, esquinas: [[0.1, 1.2], [1.1, 1.2], [1.1, 1.9], [0.1, 1.9]]}
    clases_prohibidas: [box]     # ninguna zona sobre un objeto de estas clases (la caja de prueba)

En el modo Hypersim, los muebles son las cajas 3D verdaderas de cada instancia con clase de objeto, y los objetos
del grafo se puntúan contra las instancias verdaderas (objetos.evaluar).
"""
import argparse
import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

TOL_ESCALA = 0.03
MUEBLE_ALTURA = (0.06, 2.0)      # una caja verdadera cuenta como obstáculo si toca esta franja sobre el piso


# ---------------------------------------------------------------- huincha

def _posicion(camaras, pieza, punto):
    cs = [c for c in camaras if c.get("punto") == punto and (pieza is None or c.get("pieza") == pieza)]
    if not cs:
        return None
    return {k: float(np.median([c[k] for c in cs])) for k in ("x", "y", "altura")} | {"fotos": len(cs)}


def contra_huincha(medidas, camaras, tol=TOL_ESCALA):
    filas, razones = [], []
    for m in medidas:
        t = m["tipo"]
        modelo = None
        if t == "altura_camara":
            p = _posicion(camaras, m.get("pieza"), m["punto"])
            modelo = p["altura"] if p else None
        elif t == "distancia_puntos":
            a, b = _posicion(camaras, m.get("pieza"), m["a"]), _posicion(camaras, m.get("pieza"), m["b"])
            modelo = math.hypot(a["x"] - b["x"], a["y"] - b["y"]) if a and b else None
            if modelo is not None and m["valor_m"] > 0:
                razones.append(modelo / m["valor_m"])
        fila = dict(m, modelo_m=modelo)
        if modelo is None:
            fila["nota"] = "sin calcular (faltan fotos de ese punto o el tipo no está hecho)"
        else:
            fila["error_m"] = round(modelo - m["valor_m"], 3)
            fila["error_rel"] = round(modelo / m["valor_m"] - 1, 4) if m["valor_m"] else None
        filas.append(fila)
    esc = float(np.median(razones)) - 1 if razones else None
    return {"medidas": filas, "error_escala": esc, "escala_ok": esc is not None and abs(esc) < tol,
            "distancias_usadas": len(razones)}


# ---------------------------------------------------------------- choques en planta

def huella_caja(centro, extension, R):
    """Polígono convexo (en planta) de una caja 3D orientada: centro, largo de cada lado y R objeto -> mundo."""
    from scipy.spatial import ConvexHull
    s = np.array([[i, j, k] for i in (-0.5, 0.5) for j in (-0.5, 0.5) for k in (-0.5, 0.5)])
    esq = (s * np.asarray(extension)) @ np.asarray(R).T + np.asarray(centro)
    xy = esq[:, :2]
    return xy[ConvexHull(xy).vertices]


def zona_choca(zona, poligono, paso=0.02):
    """Área (m²) de la zona de RCP que cae dentro del polígono, en una grilla de `paso` m."""
    from matplotlib.path import Path as Ruta
    e = np.asarray(zona["esquinas"], float)
    lo, hi = e.min(0), e.max(0)
    xs, ys = np.meshgrid(np.arange(lo[0], hi[0], paso) + paso / 2, np.arange(lo[1], hi[1], paso) + paso / 2)
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    dentro = Ruta(e).contains_points(pts) & Ruta(np.asarray(poligono, float)).contains_points(pts)
    return float(dentro.sum()) * paso * paso


# ---------------------------------------------------------------- Hypersim

def verdad_hypersim(escena, entrega, fotos):
    """Cajas 3D verdaderas en el marco común y píxeles válidos por instancia en las fotos usadas."""
    import estado_mundo as em
    from depto import objetos
    from publico import hypersim as hs
    d = hs.DATOS / escena / "_detail" / "mesh"
    mpa = hs.metros_por_unidad(escena)
    pre = "metadata_semantic_instance_bounding_box_object_aligned_2d_"
    pos = hs._h5(d / f"{pre}positions.hdf5") * mpa
    ext = hs._h5(d / f"{pre}extents.hdf5") * mpa
    ori = hs._h5(d / f"{pre}orientations.hdf5")
    Rg, o = np.array(entrega["mundo_a_comun"]["Rg"]), np.array(entrega["mundo_a_comun"]["o"])
    totales, clase_votos = {}, {}
    for nom in fotos:
        info = json.loads((RAIZ / "resultados" / nom / "info.json").read_text())
        _, dist, sem, inst = hs.cuadro(info["escena"], info["cam"], info["cuadro"])
        ok = np.isfinite(dist) & (inst >= 0)
        ids, n = np.unique(inst[ok], return_counts=True)
        for i, c in zip(ids, n):
            totales[int(i)] = totales.get(int(i), 0) + int(c)
        par, cnt = np.unique(np.stack([inst[ok], sem[ok]], 1), axis=0, return_counts=True)
        for (i, s), c in zip(par, cnt):
            clase_votos.setdefault(int(i), {}).setdefault(int(s), 0)
            clase_votos[int(i)][int(s)] += int(c)
    clase = {i: hs.NOMBRE_ADE.get(max(v, key=v.get), "?") for i, v in clase_votos.items() if v}

    def es_objeto(nombre):
        return em.categoria(nombre) in objetos.CATEGORIAS_OBJETO or nombre in objetos.CLASES_ESTRUCTURA_OBJETO

    cajas = {}
    for i in range(len(pos)):
        if not np.all(np.isfinite(pos[i])) or i not in clase:
            continue
        c = (pos[i] - o) @ Rg.T
        R = Rg @ ori[i]
        cajas[i] = {"clase": clase[i], "centro": c, "extension": ext[i], "R": R}
    totales = {i: t for i, t in totales.items() if i in clase and es_objeto(clase[i])}
    return cajas, totales, clase


def validar_hypersim(nombre, escena):
    from depto import objetos
    carpeta = RAIZ / "resultados" / f"depto_{nombre}"
    entrega = json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
    grafo = json.loads((carpeta / "grafo_depto.json").read_text(encoding="utf-8"))
    with open(carpeta / "objetos_obs.pkl", "rb") as fh:
        oo = pickle.load(fh)
    obs, grupos, globales = oo["observaciones"], oo["grupos"], oo["globales"]
    fotos = sorted({o.foto for o in obs} | set(entrega["fotos"]))
    cajas, totales, clase = verdad_hypersim(escena, entrega, fotos)
    minimo = max(300, int(0.002 * 1024 * 768))
    vistos = {i: t for i, t in totales.items() if t >= minimo}
    ev = objetos.evaluar(grupos, obs, vistos)
    errores = []
    for gi, k, iou in ev["emparejados"]:
        if k in cajas:
            g = globales[gi]
            errores.append(math.hypot(g["centro"][0] - cajas[k]["centro"][0], g["centro"][1] - cajas[k]["centro"][1]))
    # pureza por clase y particiones
    partidas = sum(1 for v in ev["globales_por_instancia"].values() if v > 1)
    perdidas = sum(1 for v in ev["globales_por_instancia"].values() if v == 0)
    # zonas contra los muebles verdaderos
    choques = []
    zonas = [n for n in grafo["nodos"] if n["tipo"] == "zona_rcp"]
    for z in zonas:
        for i, cj in cajas.items():
            zmin = cj["centro"][2] - 0.5 * float(np.abs(cj["R"][2] @ np.diag(cj["extension"])).sum())
            zmax = 2 * cj["centro"][2] - zmin
            if zmax < MUEBLE_ALTURA[0] or zmin > MUEBLE_ALTURA[1]:
                continue
            if cj["clase"] in ("floor", "rug", "wall", "ceiling", "windowpane", "curtain", "blind", "painting",
                               "mirror"):
                continue
            a = zona_choca(z, huella_caja(cj["centro"], cj["extension"], cj["R"]))
            if a > 0:
                choques.append({"zona": z["id"], "instancia": i, "clase": cj["clase"], "area_m2": round(a, 3)})
    # la puerta de cada conexión, según la verdad
    puertas = {}
    for gi, g in enumerate(globales):
        if g["clase"] in objetos.CLASES_ESTRUCTURA_OBJETO:
            h = {}
            for i in grupos[gi]:
                for k, v in obs[i].hist_gt.items():
                    h[k] = h.get(k, 0) + v
            puertas[g["id"]] = max(h, key=h.get) if h else None
    conex = [dict(a, puerta_instancia_verdadera=puertas.get(a.get("por"))) for a in grafo["aristas"]
             if a["rel"] == "conecta_con"]
    return {
        "objetos": {k: ev[k] for k in ("globales", "instancias", "aciertos", "precision", "exhaustividad",
                                       "pureza_observacion_mediana", "pureza_global_mediana")}
                   | {"instancias_partidas": partidas, "instancias_sin_global": perdidas,
                      "error_centro_xy_mediana_m": round(float(np.median(errores)), 3) if errores else None,
                      "error_centro_xy_p90_m": round(float(np.percentile(errores, 90)), 3) if errores else None,
                      "umbral_iou": "> 0,5"},
        "zonas": {"total": len(zonas), "sobre_muebles_verdaderos": choques, "aprueba": not choques},
        "conexiones": conex,
        "nota": "modo verdad: profundidad, etiquetas y poses de la verdad de terreno; la escala es exacta por "
                "construcción y se mide en el modo con redes",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m depto.validar")
    ap.add_argument("manifiesto")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--huincha")
    ap.add_argument("--hypersim")
    a = ap.parse_args(argv)
    carpeta = RAIZ / "resultados" / f"depto_{a.nombre}"
    salida = {}
    if a.huincha:
        import yaml
        from depto import ingestar
        y = yaml.safe_load(Path(a.huincha).read_text(encoding="utf-8"))
        entrega = json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
        cams = []
        for f in ingestar.leer(a.manifiesto):
            p = entrega["fotos"].get(Path(f["foto"]).stem)
            if p:
                M = np.array(p["pose_camara_a_comun"])
                cams.append({"pieza": f.get("pieza"), "punto": f.get("punto"), "x": M[0, 3], "y": M[1, 3],
                             "altura": M[2, 3]})
        salida["huincha"] = contra_huincha(y.get("medidas", []), cams)
        grafo = json.loads((carpeta / "grafo_depto.json").read_text(encoding="utf-8"))
        zonas = [n for n in grafo["nodos"] if n["tipo"] == "zona_rcp"]
        choques = [{"zona": z["id"], "mueble": m["nombre"], "area_m2": round(zona_choca(z, m["esquinas"]), 3)}
                   for z in zonas for m in y.get("muebles", []) if zona_choca(z, m["esquinas"]) > 0]
        prohib = set(y.get("clases_prohibidas", []))
        for n in grafo["nodos"]:
            if n["tipo"] == "objeto" and n["clase"] in prohib:
                c, d = n["centro"], n["dims_m"]
                poli = [[c[0] - d[0] / 2, c[1] - d[1] / 2], [c[0] + d[0] / 2, c[1] - d[1] / 2],
                        [c[0] + d[0] / 2, c[1] + d[1] / 2], [c[0] - d[0] / 2, c[1] + d[1] / 2]]
                choques += [{"zona": z["id"], "mueble": n["id"], "area_m2": round(zona_choca(z, poli), 3)}
                            for z in zonas if zona_choca(z, poli) > 0]
        salida["zonas"] = {"choques": choques, "aprueba": not choques}
        salida["aprueba"] = salida["huincha"]["escala_ok"] and not choques
    if a.hypersim:
        salida["hypersim"] = validar_hypersim(a.nombre, a.hypersim)
    (carpeta / "validacion.json").write_text(json.dumps(salida, indent=1, ensure_ascii=False, default=float),
                                             encoding="utf-8")
    print(json.dumps(salida, indent=1, ensure_ascii=False, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
