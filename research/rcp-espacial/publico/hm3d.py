"""Adaptador de HM3D-Sem (Matterport, licencia académica: no se sube ni se commitea nada de la casa).

    python -m publico.hm3d verdad 00861-GLAQ4DNUx5U

Modo «verdad»: el árbol del mundo de la casa entera desde las anotaciones (sin fotos ni redes): plantas por la
altura del piso, piezas = regiones anotadas, objetos = instancias anotadas, áreas y zonas de RCP con las mismas
reglas del algoritmo (depto/arbol.py, estado_mundo.buscar_zonas). Es la referencia contra la que se medirá el modo
con fotos renderizadas.

Ejes: los .glb de HM3D ya vienen con z hacia arriba (área de normales +z 218 m² contra 151 m² en x en la 00861).
Muestreo de la malla: puntos por área; el color sale de la textura (vecino más cercano, sin filtrar), así el color
de la malla semántica cae en la paleta del .semantic.txt (98,7 % en la 00861).
"""
import argparse
import collections
import csv
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
DATOS = RAIZ / "trabajo" / "hm3d" / "escena"

N_RGB, N_SEM = 2_500_000, 4_000_000
BANDA_OBSTACULO = (0.08, 1.9)    # m sobre el piso: lo que hay ahí no deja acostar a nadie
PISO_TOL = 0.08                  # m: un punto de piso a esta altura del piso de su planta
SALTO_PLANTA = 1.2               # m entre pisos de regiones para separar plantas
PIEZA_MIN_PUNTOS = 200


# ---------------------------------------------------------------- malla -> puntos

def _textura(g):
    m = g.visual.material
    img = getattr(m, "baseColorTexture", None) or getattr(m, "image", None)
    return None if img is None else np.asarray(img.convert("RGB"))


def muestrear(glb, n, rng):
    import trimesh
    escena = trimesh.load(glb)
    mallas = [g for g in escena.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
    areas = np.array([g.area for g in mallas])
    cuantos = rng.multinomial(n, areas / areas.sum())
    P, C = [], []
    for g, k in zip(mallas, cuantos):
        if k == 0:
            continue
        fa = rng.choice(len(g.faces), k, p=g.area_faces / g.area_faces.sum())
        r = rng.random((k, 2))
        malo = r.sum(1) > 1
        r[malo] = 1 - r[malo]
        w = np.column_stack([1 - r.sum(1), r])
        P.append((w[:, :, None] * g.vertices[g.faces[fa]]).sum(1))
        img = _textura(g) if getattr(g.visual, "uv", None) is not None else None
        if img is None:
            C.append(np.full((k, 3), 128, np.uint8))
            continue
        uv = (w[:, :, None] * g.visual.uv[g.faces[fa]]).sum(1) % 1.0
        h, wd = img.shape[:2]
        x = np.clip(np.round(uv[:, 0] * (wd - 1)).astype(int), 0, wd - 1)
        y = np.clip(np.round((1 - uv[:, 1]) * (h - 1)).astype(int), 0, h - 1)
        C.append(img[y, x, :3])
    return np.concatenate(P), np.concatenate(C).astype(np.uint8)


def leer_semantica(carpeta):
    nombre = carpeta.name.split("-", 1)[1]
    filas = [r for r in csv.reader(open(carpeta / f"{nombre}.semantic.txt", encoding="utf-8")) if len(r) == 4]
    return {int(r[0]): {"hex": r[1].upper(), "clase": r[2], "region": int(r[3])} for r in filas}


def nube(escena, forzar=False):
    """Puntos (P, C) con objeto de cada uno (oid, 0 = sin objeto); guardado en trabajo/hm3d/<escena>_nube.npz."""
    cache = DATOS.parent / f"{escena}_nube.npz"
    if cache.exists() and not forzar:
        d = np.load(cache)
        return d["P"], d["C"], d["oid"]
    carpeta = DATOS / escena
    nombre = escena.split("-", 1)[1]
    obj = leer_semantica(carpeta)
    por_hex = {o["hex"]: k for k, o in obj.items()}
    rng = np.random.default_rng(0)
    Ps, Cs = muestrear(carpeta / f"{nombre}.semantic.glb", N_SEM, rng)
    clave = Cs[:, 0].astype(np.int64) << 16 | Cs[:, 1].astype(np.int64) << 8 | Cs[:, 2]
    lut = {int(h, 16): k for h, k in por_hex.items()}
    ids = np.array([lut.get(int(c), 0) for c in clave])
    P, C = muestrear(carpeta / f"{nombre}.glb", N_RGB, rng)
    d, j = cKDTree(Ps).query(P, distance_upper_bound=0.05, workers=-1)
    oid = np.where(np.isfinite(d), ids[np.minimum(j, len(ids) - 1)], 0)
    np.savez_compressed(cache, P=P.astype(np.float32), C=C, oid=oid.astype(np.int32),
                        en_paleta=np.float32(np.mean(ids > 0)))
    return P.astype(np.float32), C, oid.astype(np.int32)


# ---------------------------------------------------------------- categorías y piezas

def categoria(clase):
    """Código del visor: 0 sin etiqueta, 1 piso, 2 blando, 3 firme elevado, 4 peligro, 6 estructura, 7 otro."""
    n = clase.lower()
    if n in ("floor", "rug", "shower floor", "mat", "carpet", "floor mat"):
        return 1
    if "stair" in n or n in ("step", "steps"):
        return 4
    if any(k in n for k in ("wall", "ceiling", "door", "window", "column", "beam", "frame", "railing", "shutter")):
        return 6
    if "bed stand" in n:
        return 3
    if any(k in n for k in ("bed", "sofa", "couch", "pillow", "cushion", "mattress", "armchair", "duvet")):
        return 2
    if any(k in n for k in ("table", "desk", "counter", "cabinet", "stand", "shelf", "wardrobe", "dresser",
                            "drawer", "sink", "chair", "stool", "bench", "toilet", "bathtub", "refrigerator",
                            "washing machine", "stove", "oven")):
        return 3
    return 0 if n == "unknown" else 7


TIPOS = [("baño", ("toilet", "shower", "bathtub")), ("cocina", ("refrigerator", "stove", "oven", "kitchen")),
         ("dormitorio", ("bed", "duvet", "mattress")), ("lavadero", ("washing machine",)),
         ("living", ("sofa", "couch", "tv", "television")), ("escalera", ("stair",))]


def tipo_pieza(clases):
    """Tipo de pieza por sus objetos (HM3D-Sem v0.2 no trae el tipo de la región). Regla, no verdad."""
    from depto.arbol import _calza
    for tipo, claves in TIPOS:
        excl = ("bed stand", "bedside") if tipo == "dormitorio" else ()
        if any(_calza(c, claves, excl) for c in clases):
            return tipo
    return None


# ---------------------------------------------------------------- el árbol de la verdad

def verdad(escena):
    import estado_mundo as em
    from depto import arbol, piezas as pz
    carpeta = DATOS / escena
    obj = leer_semantica(carpeta)
    P, C, oid = nube(escena)
    clase = np.array([obj[i]["clase"] if i else "unknown" for i in range(max(obj) + 1)], dtype=object)
    region_lut = np.array([obj[i]["region"] if i in obj else -1 for i in range(max(obj) + 1)])
    cat_lut = np.array([categoria(c) for c in clase], np.uint8)
    cat = cat_lut[oid]
    region = np.where(oid > 0, region_lut[oid], -1)
    es_piso = cat == 1
    z0 = float(np.percentile(P[es_piso, 2], 1))
    P = P.copy()
    P[:, 2] -= z0

    piso_reg = {int(r): float(np.median(P[es_piso & (region == r), 2])) for r in np.unique(region[es_piso])
                if r >= 0 and (es_piso & (region == r)).sum() > PIEZA_MIN_PUNTOS}
    alturas = sorted(piso_reg.values())
    grupos = [[alturas[0]]]
    for z in alturas[1:]:
        if z - grupos[-1][-1] <= SALTO_PLANTA:
            grupos[-1].append(z)
        else:
            grupos.append([z])
    z_planta = [float(np.median(g)) for g in grupos]
    planta_de = {r: int(np.argmin([abs(z - zp) for zp in z_planta])) for r, z in piso_reg.items()}
    techo = np.array(["ceiling" in c for c in clase])[oid]

    # objetos: instancias con puntos, sin la estructura grande
    objetos = []
    nombres_reg = {}
    cuenta_tipo = collections.Counter()
    for r in sorted({o["region"] for o in obj.values()}):
        t = tipo_pieza([o["clase"] for o in obj.values() if o["region"] == r]) or "pieza"
        cuenta_tipo[t] += 1
        nombres_reg[r] = f"{t} {cuenta_tipo[t]}"
    orden = np.argsort(oid, kind="stable")
    cortes = np.searchsorted(oid[orden], np.arange(max(obj) + 2))
    for k in sorted(obj):
        idx = orden[cortes[k]:cortes[k + 1]]
        if len(idx) < 30 or categoria(obj[k]["clase"]) in (1, 6) or obj[k]["clase"] == "unknown":
            continue
        Q = P[idx]
        lo, hi = np.percentile(Q, 2, 0), np.percentile(Q, 98, 0)
        r = obj[k]["region"]
        objetos.append({"id": f"o{k}", "clase": obj[k]["clase"], "centro": [round(float(v), 3) for v in (lo + hi) / 2],
                        "dims_m": [round(float(v), 3) for v in hi - lo],
                        "pieza": nombres_reg[r] if r in planta_de else None, "region": r})

    # grilla por planta: piso libre, obstáculos y peligro (escalera)
    zonas, conexiones, piezas_l, grillas = [], [], [], {}
    for i, zp in enumerate(z_planta):
        banda = (P[:, 2] > zp - 0.3) & (P[:, 2] < zp + 2.2) & ~techo
        xy = P[banda, :2]
        g = em.Grilla.__new__(em.Grilla)
        lo, hi = xy.min(0) - 0.5, xy.max(0) + 0.5
        g.x0, g.y0 = float(lo[0]), float(lo[1])
        g.nx, g.ny = int(np.ceil((hi[0] - lo[0]) / em.CELDA)), int(np.ceil((hi[1] - lo[1]) / em.CELDA))

        def contar(m):
            return g.contar(P[m, :2]) > 0

        alt = P[:, 2] - zp
        piso = contar(es_piso & (np.abs(alt) < PISO_TOL))
        piso = ndimage.binary_closing(piso, iterations=2) | piso
        obst = contar(~es_piso & ~techo & (alt > BANDA_OBSTACULO[0]) & (alt < BANDA_OBSTACULO[1]) & (cat != 4))
        peligro = contar((cat == 4) & (alt > -0.3) & (alt < BANDA_OBSTACULO[1]))
        libre = piso & ~obst & ~peligro
        # región de cada celda de piso (la más votada)
        regs = [r for r, p in planta_de.items() if p == i]
        voto = np.zeros((len(regs) + 1, g.ny, g.nx), np.int32)
        for j, r in enumerate(regs):
            voto[j + 1] = g.contar(P[es_piso & (region == r) & (np.abs(alt) < PISO_TOL), :2])
        reg = np.argmax(voto, 0)
        reg[voto.max(0) == 0] = 0
        reg = np.where(piso, ndimage.grey_closing(reg, size=3) * (reg == 0) + reg, 0)
        grillas[i] = {"g": g, "libre": libre, "peligro": peligro, "obst": obst, "reg": reg, "regs": regs, "zp": zp}
        # conexiones por lo libre (vano o puerta abierta), vistas desde los dos lados por construcción
        vistas = {f"r{j}": {tuple(c) for c in np.argwhere(libre & (reg == j))} for j in range(1, len(regs) + 1)}
        lado = {f"r{j}": j for j in range(1, len(regs) + 1)}
        for c in pz.conexiones(reg, libre, vistas, lado, em.CELDA):
            if c["conecta"]:
                a, b = nombres_reg[regs[c["a"] - 1]], nombres_reg[regs[c["b"] - 1]]
                cx, cy = g.centro(c["centro_celda"][0], c["centro_celda"][1])
                conexiones.append({"a": a, "b": b, "por": "vano", "ancho_m": c["ancho_m"],
                                   "centro": [round(float(cx), 2), round(float(cy), 2)]})
        # zonas de RCP por pieza, con la referencia en el centro de lo libre de la pieza
        for j, r in enumerate(regs, start=1):
            m = libre & (reg == j)
            area = float((piso & (reg == j)).sum()) * em.CELDA ** 2
            piezas_l.append({"nombre": nombres_reg[r], "planta": i, "region": r, "area_m2": round(area, 1),
                             "libre_m2": round(float(m.sum()) * em.CELDA ** 2, 1)})
            if m.sum() < 50:
                continue
            iy, ix = np.nonzero(m)
            ref = g.centro(float(np.median(ix)), float(np.median(iy)))
            for z in em.buscar_zonas(m, g, ref, peligro, n_max=2):
                z["id"] = f"z{len(zonas) + 1}"
                z["pieza"] = nombres_reg[r]
                z["planta"] = i
                zonas.append(z)
    plantas = [{"nivel": i, "z_piso": round(z, 3)} for i, z in enumerate(z_planta)]
    g_arbol = arbol.arbol(objetos, piezas_l, plantas, zonas, conexiones, nombre=f"HM3D {escena}")
    return {"arbol": g_arbol, "P": P, "C": C, "cat": cat, "techo": techo, "grillas": grillas,
            "objetos": objetos, "zonas": zonas, "conexiones": conexiones, "plantas": plantas, "piezas": piezas_l}


# ---------------------------------------------------------------- salidas

NODO_VISOR = {"planta": ("camara", 2.4), "pieza": ("estructura", 1.7), "area": ("otro", 1.0),
              "zona_rcp": ("zona", 0.05)}


def nodos_visor(g, planta, zp, con_objetos=True):
    """Nodos y aristas del árbol con posición 3D (z relativa al piso de la planta) para visor/index.html."""
    nodo = {n["id"]: n for n in g["nodos"]}
    padres = {e["de"]: e["a"] for e in g["aristas"] if e["rel"] == "en"}

    def planta_de(nid):
        while nid in padres and nodo[nid]["tipo"] != "planta":
            nid = padres[nid]
        return nodo[nid].get("nivel") if nid in nodo else None

    salida, ids = [], set()
    centros_pieza = {}
    for n in g["nodos"]:
        if n["tipo"] == "area":
            centros_pieza.setdefault(n["pieza"], []).append(n["centro"])
        if n["tipo"] == "zona_rcp":
            centros_pieza.setdefault(n["pieza"], []).append(n["centro"])
    for n in g["nodos"]:
        if n["tipo"] in ("casa",) or planta_de(n["id"]) != planta:
            continue
        if n["tipo"] == "objeto":
            if not con_objetos:
                continue
            c = n["centro"]
            pos = [c[0], c[1], c[2] - zp]
            cat = {2: "blando", 3: "elevado", 4: "peligro"}.get(categoria(n["clase"]), "otro")
            salida.append({"id": n["id"], "nombre": n["clase"], "categoria": cat, "pos": pos})
        elif n["tipo"] == "planta":
            cs = [p for k, v in centros_pieza.items() for p in v if nodo.get(f"p:{k}", {}).get("planta") == planta]
            c = np.mean(cs, 0) if cs else [0, 0]
            salida.append({"id": n["id"], "nombre": n["nombre"], "categoria": "camara",
                           "pos": [float(c[0]), float(c[1]), 2.4]})
        elif n["tipo"] == "pieza":
            cs = centros_pieza.get(n["nombre"])
            if not cs:
                continue
            c = np.mean(cs, 0)
            salida.append({"id": n["id"], "nombre": n["nombre"], "categoria": "estructura",
                           "pos": [float(c[0]), float(c[1]), 1.7]})
        else:
            cat, z = NODO_VISOR[n["tipo"]]
            salida.append({"id": n["id"], "nombre": n["nombre"] if n["tipo"] != "area" else n["etiqueta"],
                           "categoria": cat, "pos": [n["centro"][0], n["centro"][1], z]})
        ids.add(n["id"])
    aristas = [e for e in g["aristas"] if e["de"] in ids and e["a"] in ids]
    return {"nodos": salida, "aristas": aristas}


def exportar(v, escena, carpeta_salida=RAIZ / "resultados"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from depto import arbol
    g = v["arbol"]
    base = carpeta_salida / f"hm3d_{escena.split('-')[0]}"
    base.mkdir(parents=True, exist_ok=True)
    (base / "arbol_mundo.json").write_text(json.dumps(g, ensure_ascii=False, indent=1, default=float),
                                           encoding="utf-8")
    texto = arbol.memoria(g)
    (base / "memoria.txt").write_text(texto, encoding="utf-8")
    P, C, cat, techo = v["P"], v["C"], v["cat"], v["techo"]
    for i, pl in enumerate(v["plantas"]):
        zp = pl["z_piso"]
        m = ~techo & (P[:, 2] > zp - 0.3) & (P[:, 2] < zp + 2.2)
        sal = carpeta_salida / f"hm3d_{escena.split('-')[0]}_planta{i}"
        sal.mkdir(parents=True, exist_ok=True)
        q = P[m].copy()
        q[:, 2] -= zp
        with open(sal / "visor_nube.bin", "wb") as fh:
            fh.write(q.astype(np.float32).tobytes())
            fh.write(C[m].tobytes())
            fh.write(cat[m].astype(np.uint8).tobytes())
        (sal / "visor.json").write_text(json.dumps({"n": int(m.sum()), "camaras": [],
                                                    "min": [round(float(x), 3) for x in q.min(0)],
                                                    "max": [round(float(x), 3) for x in q.max(0)]}),
                                        encoding="utf-8")
        zonas = [z for z in v["zonas"] if z["planta"] == i]
        lineas = [l for l in texto.split("\n") if l.startswith(f"Planta {i}")] + \
                 [f"{len(zonas)} zonas posibles de RCP en esta planta (rectángulos celestes)."]
        estado = {"grafo": nodos_visor(g, i, zp), "candidatos_rcp": zonas,
                  "instrucciones": ["HM3D-Sem 00861 (Matterport, licencia académica), modo verdad: piezas, "
                                    "objetos y puertas anotados; áreas y zonas con las reglas del algoritmo.",
                                    *lineas, "El árbol entero en texto: memoria.txt"]}
        (sal / "estado_del_mundo.json").write_text(json.dumps(estado, ensure_ascii=False, default=float),
                                                   encoding="utf-8")
    # plano por planta: piezas, áreas, objetos, zonas
    n = len(v["plantas"])
    fig, axs = plt.subplots(1, n, figsize=(10 * n, 9), dpi=100)
    axs = np.atleast_1d(axs)
    paleta = plt.get_cmap("tab20")
    nodo = {x["id"]: x for x in g["nodos"]}
    for i, ax in enumerate(axs):
        gr = v["grillas"][i]
        gg = gr["g"]
        img = np.ones(gr["reg"].shape + (3,))
        for j in range(1, len(gr["regs"]) + 1):
            img[gr["reg"] == j] = np.array(paleta((j - 1) % 20)[:3]) * 0.45 + 0.55
        img[gr["obst"]] = 0.55
        img[gr["peligro"]] = (0.85, 0.25, 0.2)
        ext = [gg.x0, gg.x0 + gg.nx * 0.05, gg.y0, gg.y0 + gg.ny * 0.05]
        ax.imshow(img, origin="lower", extent=ext, interpolation="nearest")
        for x in g["nodos"]:
            if x["tipo"] == "objeto" and nodo.get(f"p:{x['pieza']}", {}).get("planta") == i:
                ax.plot(x["centro"][0], x["centro"][1], ".", color="#1e3a8a", ms=2)
            if x["tipo"] == "area" and nodo[f"p:{x['pieza']}"]["planta"] == i:
                h = x["huella"]
                ax.add_patch(plt.Rectangle((h[0], h[1]), h[2] - h[0], h[3] - h[1], fill=False, ec="#a16207",
                                           lw=0.8, ls="--"))
                ax.text(x["centro"][0], x["centro"][1], x["etiqueta"], fontsize=6, color="#713f12", ha="center")
        for p in v["piezas"]:
            if p["planta"] == i:
                cs = [x["centro"] for x in g["nodos"] if x["tipo"] == "area" and x["pieza"] == p["nombre"]]
                if cs:
                    c = np.mean(cs, 0)
                    ax.text(c[0], c[1] + 0.35, p["nombre"], fontsize=9, weight="bold", ha="center")
        for z in v["zonas"]:
            if z["planta"] == i:
                e = np.array(z["esquinas"] + z["esquinas"][:1])
                ax.fill(e[:, 0], e[:, 1], color="#06b6d4", alpha=0.35)
                ax.plot(e[:, 0], e[:, 1], color="#0e7490", lw=1.5)
                ax.text(*z["centro"], z["id"], fontsize=7, weight="bold", color="#0e7490", ha="center")
        for c in v["conexiones"]:
            if nodo[f"p:{c['a']}"]["planta"] == i:
                ax.plot(*c["centro"], "s", ms=6, mfc="none", mec="#15803d", mew=1.5)
        ax.set_aspect("equal")
        ax.set_title(f"planta {i}: piezas (color), áreas (rayado), objetos (puntos), zonas RCP (celeste), "
                     "vanos (cuadro verde)", fontsize=9)
    fig.tight_layout()
    fig.savefig(base / "plano_arbol.png")
    plt.close(fig)
    return base


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m publico.hm3d")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("verdad")
    s.add_argument("escena")
    s.add_argument("--forzar", action="store_true")
    a = ap.parse_args(argv)
    if a.forzar:
        nube(a.escena, forzar=True)
    v = verdad(a.escena)
    base = exportar(v, a.escena)
    print(json.dumps(v["arbol"]["resumen"], ensure_ascii=False, default=float))
    print("salida:", base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
