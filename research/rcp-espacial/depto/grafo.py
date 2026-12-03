"""Fase 4 del modo departamento: un solo grafo del mundo para todo el departamento.

    python -m depto.grafo trabajo/hypersim/hs_050_003/manifiesto.csv --nombre hs_050_003

Entra lo que ya dejaron las fases 1 a 3 (manifiesto, poses.json, el núcleo de cada foto) y los mapas de cada foto
(mapas.npz de Kaggle, o recalculados desde Hypersim en el modo verdad). Sale en resultados/depto_<nombre>/:
grafo_depto.json, planta.png y grafo_depto_resumen.txt.

Pasos: grilla unida (unir.fusionar) → muros → piezas (piezas.regiones, nombradas por las cámaras de adentro) →
conexiones entre piezas (piezas.conexiones; la puerta solo nombra el vano) → objetos con un id (objetos.asociar)
→ relaciones «en», «sobre», «junto a» → zonas de RCP por pieza → distancia caminable desde cada pieza a la zona
más cercana (solo por lo libre; si no hay ruta observada, se dice).

Reglas de relaciones (Astra, 26-11, antes de ver datos):
- «sobre» el piso: base a < 0,15 m. «sobre» otro objeto: base a ≤ 0,10 m de la cara de arriba del otro, con ≥ 50 %
  de su huella apoyada en la del otro y de otra familia de clase (una silla no está sobre otra silla).
- «junto a»: centros a < 0,90 m, la misma pieza y sin muro en medio; cada objeto aporta sus 2 vecinos más cercanos
  buscando entre todos (no solo los que vienen después en la lista, como grafo_escena).
- Pieza de un objeto: la que tiene ≥ 70 % de su huella; si no, queda ambigua con sus porcentajes.
Una sola planta: el marco común tiene un solo piso (registro.marco_comun). Se informa la dispersión de la altura del
piso de cada foto para ver si hay más de un nivel; la separación por niveles no está hecha.
"""
import argparse
import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from depto import ingestar, objetos, piezas, registrar, unir  # noqa: E402

SOBRE_PISO, SOBRE_GAP, SOBRE_HUELLA = 0.15, 0.10, 0.50
JUNTO_DIST, JUNTO_VECINOS = 0.90, 2
PIEZA_HUELLA = 0.70
PUERTA_A_VANO = 0.50


# ---------------------------------------------------------------- lectura

def cargar_mapas(nom):
    """(mapas, instancia o None) de una foto: mapas.npz si está; si es del modo verdad, desde Hypersim."""
    carpeta = RAIZ / "resultados" / nom
    if (carpeta / "mapas.npz").exists():
        m = dict(np.load(carpeta / "mapas.npz", allow_pickle=False))
        inst = np.load(carpeta / "instancia.npy") if (carpeta / "instancia.npy").exists() else None
        return m, inst
    info = json.loads((carpeta / "info.json").read_text(encoding="utf-8"))
    if "escena" in info:
        from publico import hypersim
        return hypersim.mapas_de_foto(info)
    raise FileNotFoundError(f"{nom}: no hay mapas.npz ni datos para recalcularlo")


def fotos_del_depto(manifiesto, entrega):
    """[(nombre, pieza, M cámara -> común, fila del manifiesto o None)], incluidas las fotos sin piso."""
    filas = ingestar.leer(manifiesto)
    salida = [(Path(f["foto"]).stem, f.get("pieza"), np.array(entrega["fotos"][Path(f["foto"]).stem]
                                                           ["pose_camara_a_comun"]), f) for f in filas]
    vistos = {s[0] for s in salida}
    for nom, p in sorted(entrega["fotos"].items()):
        if p.get("sin_piso") and nom not in vistos:
            salida.append((nom, p.get("pieza"), np.array(p["pose_camara_a_comun"]), None))
    return salida


def por_foto(nom, M, cache):
    """Observaciones de objetos y celdas de muro (xy en el marco común) de una foto, guardadas en `cache`."""
    archivo = Path(cache) / f"{nom}.pkl"
    if archivo.exists():
        with open(archivo, "rb") as fh:
            return pickle.load(fh)
    m, inst = cargar_mapas(nom)
    obs = objetos.observaciones_de_foto(nom, m, M, inst)
    for o in obs:
        o._arbol = None
    P = np.asarray(m["puntos"], np.float64)
    valido = np.asarray(m["valido"], bool) & np.isfinite(P).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    ids_muro = [k for k, v in nombres.items() if v.split(",")[0].strip().lower() in piezas.MUROS]
    msk = valido & np.isin(np.asarray(m["etiquetas"]).astype(int), ids_muro)
    Pw = P[msk] @ M[:3, :3].T + M[:3, 3]
    alto = (Pw[:, 2] >= piezas.ALTURA_MURO[0]) & (Pw[:, 2] <= piezas.ALTURA_MURO[1])
    muro_xy = np.unique(np.floor(Pw[alto, :2] / unir.CELDA).astype(np.int64), axis=0)
    salida = {"obs": obs, "muro_celdas": muro_xy}
    archivo.parent.mkdir(parents=True, exist_ok=True)
    with open(archivo, "wb") as fh:
        pickle.dump(salida, fh)
    return salida


# ---------------------------------------------------------------- relaciones

def huella(obj_vox):
    """Celdas (ix, iy) de 10 cm que ocupa un objeto visto desde arriba."""
    return {tuple(v) for v in np.unique(np.asarray(obj_vox)[:, :2], axis=0)}


def relaciones(globales, vox_de, pieza_de, pared, x0, y0, celda):
    aristas = []
    fam = {g["id"]: objetos.familia(g["clase"]) for g in globales}
    huellas = {g["id"]: huella(vox_de[g["id"]]) for g in globales}
    for g in globales:
        if g["altura_min_m"] < SOBRE_PISO:
            aristas.append({"de": g["id"], "a": "piso", "rel": "sobre"})
            continue
        mejor = None
        for b in globales:
            if b["id"] == g["id"] or fam[b["id"]] == fam[g["id"]]:
                continue
            if abs(b["altura_max_m"] - g["altura_min_m"]) > SOBRE_GAP:
                continue
            apoyo = len(huellas[g["id"]] & huellas[b["id"]]) / max(1, len(huellas[g["id"]]))
            if apoyo >= SOBRE_HUELLA and (mejor is None or apoyo > mejor[0]):
                mejor = (apoyo, b["id"])
        if mejor:
            aristas.append({"de": g["id"], "a": mejor[1], "rel": "sobre", "apoyo": round(mejor[0], 2)})
    junto = set()
    for g in globales:
        cand = []
        for b in globales:
            if b["id"] == g["id"] or pieza_de.get(b["id"]) is None or pieza_de.get(b["id"]) != pieza_de.get(g["id"]):
                continue
            d = math.hypot(g["centro"][0] - b["centro"][0], g["centro"][1] - b["centro"][1])
            if d < JUNTO_DIST and not muro_entre(g["centro"], b["centro"], pared, x0, y0, celda):
                cand.append((d, b["id"]))
        for d, bid in sorted(cand)[:JUNTO_VECINOS]:
            junto.add((min(g["id"], bid), max(g["id"], bid), round(d, 2)))
    for a, b, d in sorted(junto):
        aristas.append({"de": a, "a": b, "rel": "junto a", "dist": d})
    return aristas


def muro_entre(p, q, pared, x0, y0, celda):
    n = max(2, int(math.hypot(q[0] - p[0], q[1] - p[1]) / (celda / 2)))
    for t in np.linspace(0, 1, n):
        ix = int(math.floor((p[0] + t * (q[0] - p[0]) - x0) / celda))
        iy = int(math.floor((p[1] + t * (q[1] - p[1]) - y0) / celda))
        if 0 <= iy < pared.shape[0] and 0 <= ix < pared.shape[1] and pared[iy, ix]:
            return True
    return False


# ---------------------------------------------------------------- todo junto

def construir(manifiesto, nombre, min_puntos_libre=1):
    import estado_mundo as em
    carpeta = RAIZ / "resultados" / f"depto_{nombre}"
    entrega = json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
    fotos = fotos_del_depto(manifiesto, entrega)

    # 1. grilla unida (fase 3) y lo que vio libre cada foto
    obs_grilla, libres_foto, alturas_piso = [], {}, []
    for nom, pieza, M, fila in fotos:
        if fila is None:
            continue
        nuc = registrar.nucleo_de_foto(fila, carpeta / "nucleo")
        if not bool(nuc["fiable"]):
            continue
        o = {"foto": nom, "punto": fila.get("punto"),
             **{k: unir.piso_a_comun(nuc[k], nuc["R"], nuc["O"], M) for k in ("libre", "ocupado", "peligro")}}
        obs_grilla.append(o)
        libres_foto[nom] = o["libre"]
        P0 = np.array([[0.0, 0.0, 0.0]]) @ nuc["R"] + nuc["O"]          # el piso bajo la cámara, en la cámara
        alturas_piso.append(float((P0 @ M[:3, :3].T + M[:3, 3])[0, 2]))
    res = unir.fusionar(obs_grilla, min_puntos_libre=min_puntos_libre)
    x0, y0, nx, ny, celda = res["x0"], res["y0"], res["nx"], res["ny"], res["celda"]
    libre = res["estado"] == unir.LIBRE
    peligro = res["estado"] == unir.PELIGRO

    def a_celdas(xy):
        xy = np.asarray(xy, float).reshape(-1, 2)
        ix = np.floor((xy[:, 0] - x0) / celda).astype(int)
        iy = np.floor((xy[:, 1] - y0) / celda).astype(int)
        ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
        return {(int(a), int(b)) for a, b in zip(iy[ok], ix[ok])}

    vistas = {nom: a_celdas(xy) for nom, xy in libres_foto.items()}

    # 2. objetos y muros de cada foto (también las fotos sin piso: aportan por su pose)
    observaciones, cuenta_muro = [], np.zeros((ny, nx), np.int32)
    for nom, pieza, M, fila in fotos:
        d = por_foto(nom, M, carpeta / "por_foto")
        for o in d["obs"]:
            o.pieza = pieza
        observaciones.extend(d["obs"])
        mc = d["muro_celdas"]
        if len(mc):
            ix = np.floor(((mc[:, 0] + 0.5) * unir.CELDA - x0) / celda).astype(int)
            iy = np.floor(((mc[:, 1] + 0.5) * unir.CELDA - y0) / celda).astype(int)
            ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
            vista = np.zeros((ny, nx), bool)
            vista[iy[ok], ix[ok]] = True
            cuenta_muro += vista
    pared = cuenta_muro >= 1

    # 3. piezas y conexiones
    reg, n_reg = piezas.regiones(res["estado"], pared, celda)
    camaras = [{"foto": nom, "x": float(M[0, 3]), "y": float(M[1, 3]), "pieza": pieza} for nom, pieza, M, _ in fotos]
    nombres = piezas.nombrar(reg, camaras, x0, y0, celda)
    pid, nombre_pieza = piezas.piezas_por_nombre(reg, nombres)
    lado = {c["foto"]: piezas.region_de_punto(pid, c["x"], c["y"], x0, y0, celda) for c in camaras}
    cons = piezas.conexiones(pid, libre, vistas, lado, celda)

    # 4. objetos con id
    grupos, info_asoc = objetos.asociar(observaciones)
    globales, vox_de, pieza_de = [], {}, {}
    for k, g in enumerate(grupos):
        o = objetos.objeto_global(g, observaciones, f"o{k + 1}")
        vox = np.unique(np.concatenate([observaciones[i].vox for i in g]), axis=0)
        cel = a_celdas((vox[:, :2] + 0.5) * objetos.VOXEL)
        cuenta = {}
        for iy, ix in cel:
            p = int(pid[iy, ix])
            cuenta[p] = cuenta.get(p, 0) + 1
        tot = max(1, sum(cuenta.values()))
        mejor = max(cuenta, key=cuenta.get) if cuenta else 0
        o["pieza"] = nombre_pieza.get(mejor) if mejor and cuenta[mejor] / tot >= PIEZA_HUELLA else None
        o["piezas_huella"] = {nombre_pieza.get(p, "fuera"): round(c / tot, 2) for p, c in sorted(cuenta.items())}
        o["grupo"] = [observaciones[i].foto for i in g]
        globales.append(o)
        vox_de[o["id"]] = vox
        pieza_de[o["id"]] = o["pieza"]

    # 5. la puerta de cada vano
    puertas = [g for g in globales if g["clase"] in objetos.CLASES_ESTRUCTURA_OBJETO]
    for c in cons:
        cx = x0 + (c["centro_celda"][0] + 0.5) * celda
        cy = y0 + (c["centro_celda"][1] + 0.5) * celda
        c["centro"] = [round(cx, 2), round(cy, 2)]
        cerca = []
        for p in puertas:
            v = (vox_de[p["id"]][:, :2] + 0.5) * objetos.VOXEL
            d = float(np.min(np.hypot(v[:, 0] - cx, v[:, 1] - cy)))
            if d <= PUERTA_A_VANO:
                cerca.append((d, p["id"]))
        c["puerta"] = min(cerca)[1] if cerca else None
        c["a"], c["b"] = nombre_pieza[c["a"]], nombre_pieza[c["b"]]

    # 6. zonas por pieza y distancia caminable desde cada pieza
    g_zona = em.Grilla.__new__(em.Grilla)
    g_zona.x0, g_zona.y0, g_zona.nx, g_zona.ny = x0, y0, nx, ny
    zonas = []
    for p, nomp in sorted(nombre_pieza.items()):
        cams = [c for c in camaras if lado.get(c["foto"]) == p]
        if not cams:
            continue
        ref = [float(np.median([c["x"] for c in cams])), float(np.median([c["y"] for c in cams]))]
        for z in em.buscar_zonas(libre & (pid == p), g_zona, ref, peligro):
            z["id"] = f"z{len(zonas) + 1}"
            z["pieza"] = nomp
            zonas.append(z)
    bloq = piezas.bloqueado_de(libre)
    grafo_libre = piezas._grafo(bloq, celda)
    mejor_por_pieza = {}
    for c in camaras:
        p = lado.get(c["foto"])
        if not p or not zonas:
            continue
        d = piezas.distancias_desde(libre, x0, y0, celda, (c["x"], c["y"]), grafo_libre, bloq)
        for z in zonas:
            ix, iy = piezas.celda_de(z["centro"][0], z["centro"][1], x0, y0, celda)
            dz = float(d[iy, ix]) if 0 <= iy < ny and 0 <= ix < nx else math.inf
            nomp = nombre_pieza[p]
            if math.isfinite(dz) and (nomp not in mejor_por_pieza or dz < mejor_por_pieza[nomp]["distancia_m"]):
                mejor_por_pieza[nomp] = {"zona": z["id"], "distancia_m": round(dz, 2), "desde_foto": c["foto"]}
    for nomp in nombre_pieza.values():
        mejor_por_pieza.setdefault(nomp, {"zona": None, "distancia_m": None, "desde_foto": None,
                                          "nota": "sin ruta observada a una zona"})

    # 7. el grafo
    nodos = [{"id": "depto", "tipo": "departamento", "nombre": nombre},
             {"id": "planta0", "tipo": "planta", "nivel": 0}]
    aristas = [{"de": "planta0", "a": "depto", "rel": "en"}]
    area = {p: float(((pid == p) & (res["estado"] != unir.DESCONOCIDO)).sum()) * celda * celda
            for p in nombre_pieza}
    for p, nomp in sorted(nombre_pieza.items()):
        n_cam = sum(1 for c in camaras if lado.get(c["foto"]) == p)
        nodos.append({"id": f"p:{nomp}", "tipo": "pieza", "nombre": nomp, "area_observada_m2": round(area[p], 2),
                      "libre_m2": round(float((libre & (pid == p)).sum()) * celda * celda, 2), "fotos_desde_adentro": n_cam,
                      "zona_mas_cercana": mejor_por_pieza[nomp]})
        aristas.append({"de": f"p:{nomp}", "a": "planta0", "rel": "en"})
    for c in cons:
        if c["conecta"]:
            aristas.append({"de": f"p:{c['a']}", "a": f"p:{c['b']}", "rel": "conecta_con", "por": c["puerta"] or "vano",
                            "ancho_m": c["ancho_m"], "centro": c["centro"], "fotos_por_lado": c["fotos_por_lado"]})
    for g in globales:
        nodos.append({"id": g["id"], "tipo": "objeto", **{k: g[k] for k in ("clase", "categoria", "centro", "dims_m",
                                                                           "altura_min_m", "altura_max_m", "n_fotos",
                                                                           "confirmado", "piezas_huella")},
                      "fotos": g["fotos"][:12]})
        aristas.append({"de": g["id"], "a": f"p:{g['pieza']}" if g["pieza"] else "planta0",
                        "rel": "en" if g["pieza"] else "en (pieza ambigua)"})
    aristas += relaciones(globales, vox_de, pieza_de, pared, x0, y0, celda)
    for z in zonas:
        nodos.append({"id": z["id"], "tipo": "zona_rcp", **{k: z[k] for k in ("centro", "esquinas", "angulo_grados",
                                                                             "largo_m", "ancho_m", "espacio_justo",
                                                                             "distancia_peligro_m")}})
        aristas.append({"de": z["id"], "a": f"p:{z['pieza']}", "rel": "en"})

    resumen = {
        "fotos": len(fotos), "fotos_con_grilla": len(obs_grilla), "fotos_sin_piso": sum(f[3] is None for f in fotos),
        "poses": entrega["modo"], "grilla": res["resumen"],
        "altura_piso_fotos": {"min": round(min(alturas_piso), 3), "max": round(max(alturas_piso), 3)}
        if alturas_piso else None,
        "muro_celdas": int(pared.sum()), "regiones": n_reg, "piezas": nombre_pieza,
        "conexiones": [{k: c[k] for k in ("a", "b", "ancho_m", "franja_ok", "vista_desde_los_dos_lados", "conecta",
                                          "puerta", "centro")} for c in cons],
        "objetos": {"observaciones": len(observaciones), "globales": len(globales),
                    "confirmados": sum(g["confirmado"] for g in globales), **info_asoc},
        "zonas": len(zonas), "zona_mas_cercana_por_pieza": mejor_por_pieza,
    }
    grafo = {"version": 1, "aviso": em.AVISO, "marco": "metros; z arriba, z = 0 en el piso común",
             "reglas": {"objetos": {"voxel": objetos.VOXEL, "cobertura_menor": objetos.COB_MENOR,
                                    "cobertura_mayor": objetos.COB_MAYOR, "apoyo_min": objetos.APOYO_MIN,
                                    "ventaja": objetos.VENTAJA},
                        "piezas": {"cierre_puerta_m": piezas.CIERRE_PUERTA, "vano_min_m": piezas.VANO_MIN,
                                   "fondo_m": piezas.FONDO},
                        "relaciones": {"sobre_piso_m": SOBRE_PISO, "sobre_gap_m": SOBRE_GAP,
                                       "sobre_huella": SOBRE_HUELLA, "junto_m": JUNTO_DIST},
                        "grilla": res["reglas"]},
             "resumen": resumen, "nodos": nodos, "aristas": aristas}
    (carpeta / "grafo_depto.json").write_text(json.dumps(grafo, ensure_ascii=False, indent=1, default=float),
                                              encoding="utf-8")
    np.savez_compressed(carpeta / "grafo_grillas.npz", estado=res["estado"], pared=pared, pieza=pid, region=reg,
                        origen=np.array([x0, y0, celda]))
    with open(carpeta / "objetos_obs.pkl", "wb") as fh:
        pickle.dump({"observaciones": observaciones, "grupos": grupos, "globales": globales}, fh)
    dibujar(res, pared, pid, nombre_pieza, globales, cons, zonas, camaras, carpeta / "planta.png",
            f"{nombre}: {len(fotos)} fotos, poses {entrega['modo']}")
    return grafo


def dibujar(res, pared, pid, nombre_pieza, globales, cons, zonas, camaras, salida, titulo):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x0, y0, celda = res["x0"], res["y0"], res["celda"]
    ext = [x0, x0 + res["nx"] * celda, y0, y0 + res["ny"] * celda]
    img = np.full(res["estado"].shape + (3,), 0.85)
    paleta = plt.get_cmap("Pastel1")
    for p in nombre_pieza:
        img[(pid == p) & (res["estado"] == unir.LIBRE)] = paleta((p - 1) % 9)[:3]
    img[res["estado"] == unir.OCUPADO] = 0.45
    img[res["estado"] == unir.PELIGRO] = (0.75, 0.22, 0.17)
    img[pared] = 0.05
    fig, ax = plt.subplots(figsize=(9, 9), dpi=150)
    ax.imshow(img, origin="lower", extent=ext, interpolation="nearest")
    for p, nomp in nombre_pieza.items():
        iy, ix = np.nonzero(pid == p)
        if len(ix):
            ax.text(x0 + (np.median(ix) + 0.5) * celda, y0 + (np.median(iy) + 0.5) * celda, nomp, fontsize=11,
                    weight="bold", ha="center", color="#333")
    for c in camaras:
        ax.plot(c["x"], c["y"], ".", color="#e67e22", ms=2)
    for g in globales:
        if g["confirmado"]:
            ax.plot(g["centro"][0], g["centro"][1], "o", color="#1f6fb2" if g["categoria"] != "puerta" else "#8e44ad",
                    ms=3)
    for c in cons:
        ax.plot(*c["centro"], marker="s", ms=9, mfc="none", mew=2, color="#27ae60" if c["conecta"] else "#c0392b")
        ax.text(c["centro"][0], c["centro"][1] + 0.2, f"{c['ancho_m']:.2f} m" + (" (puerta)" if c["puerta"] else ""),
                fontsize=7, ha="center")
    for z in zonas:
        e = np.array(z["esquinas"] + z["esquinas"][:1])
        ax.plot(e[:, 0], e[:, 1], color="#0e7490", lw=2)
        ax.text(*z["centro"], z["id"], color="#0e7490", ha="center", va="center", fontsize=8, weight="bold")
    ax.set_title(titulo + "\nmuro negro, ocupado gris, libre en el color de la pieza; cuadrado verde = conecta",
                 fontsize=9)
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(salida)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m depto.grafo")
    ap.add_argument("manifiesto")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--min-puntos-libre", type=int, default=1)
    a = ap.parse_args(argv)
    g = construir(a.manifiesto, a.nombre, a.min_puntos_libre)
    print(json.dumps(g["resumen"], indent=1, ensure_ascii=False, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
