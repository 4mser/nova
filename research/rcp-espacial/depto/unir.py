"""Fase 3 del modo departamento: una sola grilla del piso con la evidencia de todas las fotos (log-odds).

Entra la grilla de cada foto (libre, ocupado, peligro: centros de celda del núcleo, estado_mundo + mapa_vivo) ya
llevada al marco común con su pose (depto/registrar.py: en_comun). Sale una grilla por pieza con un estado por
celda y la cuenta de evidencia que lo sostiene.

Reglas (planteadas con Astra el 26-11, antes de ver datos):
- Cada foto vota una vez por celda, aunque el núcleo entregue 4 subpuntos por celda.
- Libre resta 1 y ocupado suma 2: una vista ocupada le gana a una libre, pero tres libres le ganan a una ocupada.
  En la v0 (mapa_vivo) lo ocupado ganaba siempre; eso dejaba las celdas que una sola foto vio mal como muebles.
- Libre solo con al menos dos fotos que lo vean libre (min_fotos_libre = 2, como dice el informe: «dos vistas»).
- SIN DECIDIR: la nota del acuerdo con Astra dice «dos puntos de captura» (A, B, C), no dos fotos. Está como
  opción (min_puntos_libre = 2, --min-puntos-libre 2) pero no es el valor por defecto: con una ronda desde un
  solo punto deja 0 m² libres. Lo decide Benja.
- El peligro veta: una sola foto que vea peligro en una celda la deja como peligro.
- La suma se satura (L_MIN, L_MAX) una sola vez, al final. Saturar después de cada foto hacía depender el estado
  del orden de captura (Astra, 26-11 noche): en una escena estática el orden no es evidencia.
"""
import numpy as np

CELDA = 0.05
DESCONOCIDO, LIBRE, OCUPADO, PELIGRO = 0, 1, 2, 3        # los mismos códigos que mapa_vivo
L_LIBRE, L_OCUPADO = -1.0, 2.0
L_MIN, L_MAX = -6.0, 8.0
MARGEN = 0.5                                             # m alrededor de lo observado


def _indices(xy, x0, y0, nx, ny, celda):
    xy = np.asarray(xy, float).reshape(-1, 2)
    ix = np.floor((xy[:, 0] - x0) / celda).astype(int)
    iy = np.floor((xy[:, 1] - y0) / celda).astype(int)
    ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    return np.unique(iy[ok] * nx + ix[ok])                 # una vez por celda y por foto


def fusionar(observaciones, celda=CELDA, min_fotos_libre=2, min_puntos_libre=1):
    """observaciones: [{"foto", "punto", "libre", "ocupado", "peligro"}] con puntos xy (m) en el marco común.

    Devuelve x0, y0, nx, ny, celda, estado (ny, nx) uint8, L (log-odds), n_libre / n_ocupado (fotos por celda),
    n_puntos_libre (puntos de captura distintos que la ven libre), conflictos y resumen en m²."""
    todos = [np.asarray(o[k], float).reshape(-1, 2) for o in observaciones for k in ("libre", "ocupado", "peligro")]
    todos = [t for t in todos if len(t)]
    if not todos:
        raise ValueError("ninguna foto trae celdas")
    xy = np.concatenate(todos)
    lo = np.floor((xy.min(0) - MARGEN) / celda) * celda
    hi = np.ceil((xy.max(0) + MARGEN) / celda) * celda
    nx, ny = int(round((hi[0] - lo[0]) / celda)), int(round((hi[1] - lo[1]) / celda))
    n = nx * ny
    L = np.zeros(n)
    n_libre, n_ocupado = np.zeros(n, int), np.zeros(n, int)
    peligro = np.zeros(n, bool)
    puntos_libre = {}
    for o in observaciones:
        il = _indices(o["libre"], lo[0], lo[1], nx, ny, celda)
        io = _indices(o["ocupado"], lo[0], lo[1], nx, ny, celda)
        ip = _indices(o["peligro"], lo[0], lo[1], nx, ny, celda)
        il = np.setdiff1d(il, io)                         # si una foto dice las dos cosas, vale lo ocupado
        L[il] += L_LIBRE
        L[io] += L_OCUPADO
        n_libre[il] += 1
        n_ocupado[io] += 1
        peligro[ip] = True
        puntos_libre.setdefault(o.get("punto"), np.zeros(n, bool))[il] = True
    n_puntos = np.sum(list(puntos_libre.values()), axis=0) if puntos_libre else np.zeros(n, int)
    np.clip(L, L_MIN, L_MAX, out=L)     # al final: con saturación paso a paso decidía el orden de las fotos

    estado = np.full(n, DESCONOCIDO, np.uint8)
    estado[(L < 0) & (n_libre >= min_fotos_libre) & (n_puntos >= min_puntos_libre)] = LIBRE
    estado[L > 0] = OCUPADO
    estado[peligro] = PELIGRO
    conflicto = (n_libre > 0) & (n_ocupado > 0)
    nombres = {DESCONOCIDO: "desconocido", LIBRE: "libre", OCUPADO: "ocupado", PELIGRO: "peligro"}
    a = celda * celda
    forma = (ny, nx)
    return {
        "x0": float(lo[0]), "y0": float(lo[1]), "nx": nx, "ny": ny, "celda": celda,
        "estado": estado.reshape(forma), "L": L.reshape(forma), "n_libre": n_libre.reshape(forma),
        "n_ocupado": n_ocupado.reshape(forma), "n_puntos_libre": np.asarray(n_puntos).reshape(forma),
        "reglas": {"L_libre": L_LIBRE, "L_ocupado": L_OCUPADO, "min_fotos_libre": min_fotos_libre,
                   "min_puntos_libre": min_puntos_libre},
        "conflictos": {"celdas": int(conflicto.sum()),
                       "quedaron": {nombres[k]: int((estado[conflicto] == k).sum()) for k in nombres}},
        "resumen": {f"{nombres[k]}_m2": float((estado == k).sum()) * a for k in nombres}
                   | {"vista_una_sola_foto_m2": float(((n_libre + n_ocupado) == 1).sum()) * a,
                      "fotos": len(observaciones)},
    }


def centros(res, codigo):
    """Centros xy (m) de las celdas con ese estado."""
    iy, ix = np.nonzero(res["estado"] == codigo)
    return np.column_stack([res["x0"] + (ix + 0.5) * res["celda"], res["y0"] + (iy + 0.5) * res["celda"]])


def piso_a_comun(xy, R, O, M):
    """Puntos xy del piso de una foto (marco de estado_mundo) -> xy del marco común, con su pose cámara->común M."""
    xy = np.asarray(xy, float).reshape(-1, 2)
    if len(xy) == 0:
        return np.zeros((0, 2))
    P = np.column_stack([xy, np.zeros(len(xy))]) @ R + O
    return (P @ M[:3, :3].T + M[:3, 3])[:, :2]


def como_v0(observaciones, celda=CELDA):
    """La regla de mapa_vivo, para comparar: lo ocupado gana y libre basta con una foto."""
    res = fusionar(observaciones, celda, min_fotos_libre=1)
    e = np.full_like(res["estado"], DESCONOCIDO)
    e[res["n_libre"] > 0] = LIBRE
    e[res["n_ocupado"] > 0] = OCUPADO
    e[res["estado"] == PELIGRO] = PELIGRO
    res["estado"] = e
    return res


def zonas(res, ref=(0.0, 0.0)):
    """Zonas de RCP sobre lo libre de la grilla fusionada, con la misma búsqueda del núcleo (estado_mundo)."""
    import estado_mundo as em
    libre = res["estado"] == LIBRE
    if not libre.any():
        return []
    g = em.Grilla.__new__(em.Grilla)
    g.x0, g.y0, g.nx, g.ny = res["x0"], res["y0"], res["nx"], res["ny"]
    return em.buscar_zonas(libre, g, list(ref), res["estado"] == PELIGRO)


def dibujar(res, camaras, zs, salida, titulo=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    cmap = ListedColormap(["#d9d9d9", "#ffffff", "#303030", "#c0392b"])
    ext = [res["x0"], res["x0"] + res["nx"] * res["celda"], res["y0"], res["y0"] + res["ny"] * res["celda"]]
    fig, ax = plt.subplots(figsize=(7, 7), dpi=150)
    ax.imshow(res["estado"], origin="lower", extent=ext, cmap=cmap, vmin=0, vmax=3, interpolation="nearest")
    for z in zs:
        e = np.array(z["esquinas"] + z["esquinas"][:1])
        ax.plot(e[:, 0], e[:, 1], color="#1f6fb2", lw=2)
        ax.text(*z["centro"], z["id"], color="#1f6fb2", ha="center", va="center", fontsize=9, weight="bold")
    for k, c in enumerate(camaras):
        a = np.radians(c["rumbo"])
        ax.arrow(c["x"], c["y"], 0.15 * np.sin(a), 0.15 * np.cos(a), head_width=0.04, color="#e67e22")
        ax.text(c["x"], c["y"], str(k + 1), fontsize=6, color="#e67e22")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title(titulo, fontsize=9)
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(salida)
    plt.close(fig)


def main(argv=None):
    import argparse
    import json
    import sys
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(raiz))
    from depto import ingestar, registrar
    import mapa_vivo

    ap = argparse.ArgumentParser(prog="python -m depto.unir")
    ap.add_argument("manifiesto")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--min-puntos-libre", type=int, default=1)
    a = ap.parse_args(argv)
    carpeta = raiz / "resultados" / f"depto_{a.nombre}"
    entrega = json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
    filas = ingestar.leer(a.manifiesto)
    obs, v0_obs, camaras = [], [], []
    r0 = filas[0]["rumbo"]
    for f in filas:
        nom = Path(f["foto"]).stem
        nuc = registrar.nucleo_de_foto(f, carpeta / "nucleo")
        p = entrega["fotos"][nom]
        M = np.array(p["pose_camara_a_comun"])
        camaras.append({"x": M[0, 3], "y": M[1, 3], "rumbo": p["rumbo"]})
        if not bool(nuc["fiable"]):
            continue
        obs.append({"foto": nom, "punto": f.get("punto"),
                    **{k: piso_a_comun(nuc[k], nuc["R"], nuc["O"], M) for k in ("libre", "ocupado", "peligro")}})
        if r0 is not None and f["rumbo"] is not None:     # la v0: giroscopio + pivote de 30 cm
            rel = float((f["rumbo"] - r0 + 180) % 360 - 180)
            v0_obs.append({"foto": nom, "punto": f.get("punto"),
                           **{k: mapa_vivo.al_mapa(nuc[k], rel) if len(nuc[k]) else np.zeros((0, 2))
                              for k in ("libre", "ocupado", "peligro")}})
    res = fusionar(obs, min_puntos_libre=a.min_puntos_libre)
    zs = zonas(res)
    v0 = None
    if v0_obs:
        res_v0 = como_v0(v0_obs)
        v0 = {"libre_m2": float((res_v0["estado"] == LIBRE).sum()) * res_v0["celda"] ** 2,
              "zonas": len(zonas(res_v0))}
    np.savez_compressed(carpeta / "grilla.npz", **{k: res[k] for k in ("estado", "L", "n_libre", "n_ocupado",
                                                                     "n_puntos_libre")},
                        origen=np.array([res["x0"], res["y0"], res["celda"]]))
    informe = {"modo_poses": entrega["modo"], "reglas": res["reglas"], "resumen": res["resumen"],
               "conflictos": res["conflictos"], "zonas": zs, "v0_giroscopio": v0}
    (carpeta / "unir.json").write_text(json.dumps(informe, indent=1, default=float), encoding="utf-8")
    dibujar(res, camaras, zs, carpeta / "planta.png",
            f"{len(obs)} fotos, poses {entrega['modo']}; libre con >= {res['reglas']['min_fotos_libre']} fotos")
    print(json.dumps(informe, indent=1, default=float, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
