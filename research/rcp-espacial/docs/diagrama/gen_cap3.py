"""Figura, tablas y cifras del capitulo 3 (MoGe-2 y Mask2Former), desde la salida guardada de la foto 1.

    python docs/diagrama/gen_cap3.py      # desde la raiz del repo; escribe docs/diagrama/gen/

No corre ninguna red: lee resultados/<foto>/mapas.npz, que salio del kernel de Kaggle, y comprueba con
asserts que los puntos cumplen la proyeccion de camara estenopeica con la K guardada.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

RAIZ = Path(__file__).resolve().parents[2]
GEN = Path(__file__).resolve().parent / "gen"
FOTO = "vivo_20261125_111249_896"
sys.path.insert(0, str(RAIZ))
import estado_mundo as em  # noqa: E402

# (clase, solo pixeles con la normal a menos de 15 grados de la vertical): en la mesa se quiere la cubierta,
# no el frente
EJEMPLOS = [("floor", True), ("wall", False), ("ceiling", False), ("swivel chair", False), ("table", True)]
NOMBRE_CAT = {v: k for k, v in em.CAT.items()}
COLOR_CAT = {"sin": "#ffffff", "suelo": "#22c55e", "blando": "#f97316", "elevado": "#3b82f6", "peligro": "#ef4444",
             "persona": "#a855f7", "estructura": "#d4d4d4", "otro": "#eab308"}


def coma(x, d=1):
    x = round(float(x), d) + 0.0     # sin "-0,00"
    return f"{x:.{d}f}".replace(".", "{,}").replace("-", "$-$")


def cargar():
    m = dict(np.load(RAIZ / "resultados" / FOTO / "mapas.npz", allow_pickle=True))
    m["nombres"] = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    return m


def pixel_tipico(lab, k, extra=None):
    """Un pixel bien adentro de la clase k (lejos de los bordes), el mas cercano a la mediana de esos pixeles."""
    base = (lab == k) if extra is None else (lab == k) & extra
    interior = ndimage.binary_erosion(base, structure=np.ones((31, 31), bool))
    if not interior.any():
        interior = base
    vs, us = np.nonzero(interior)
    cu, cv = np.median(us), np.median(vs)
    i = int(np.argmin((us - cu) ** 2 + (vs - cv) ** 2))
    return int(us[i]), int(vs[i])


def horizontal_10(N, n):
    Nu = N / np.maximum(np.linalg.norm(N, axis=-1, keepdims=True), 1e-6)
    return np.abs(Nu @ n) > math.cos(math.radians(10))


def main():
    m = cargar()
    rgb, P, N, valido, K, lab = m["rgb"], m["puntos"].astype(np.float64), m["normales"].astype(np.float64), \
        m["valido"], m["intrinsecos"].astype(np.float64), m["etiquetas"].astype(int)
    H, W = lab.shape
    nombres = m["nombres"]
    cat = np.zeros((H, W), np.int8)
    for k, v in nombres.items():
        cat[lab == k] = em.CAT[em.categoria(v)]
    valido = valido & np.isfinite(P).all(-1)
    hay_normales = bool(np.mean(np.abs(N[valido]).sum(-1) > 0.5) > 0.5)
    n, d, metodo, rms, _ = em.ajustar_piso(P, N, cat, valido, hay_normales)
    n = n / np.linalg.norm(n)
    altura = P @ n + d                      # m sobre el piso ajustado; la camara queda a d
    assert metodo.startswith("etiquetas"), metodo

    # 1) los puntos son profundidad por rayo: u = fx X/Z + cx, en coordenadas normalizadas al centro del pixel
    fx, fy, cx, cy = K[0, 0] * W, K[1, 1] * H, K[0, 2] * W, K[1, 2] * H
    vv, uu = np.mgrid[0:H, 0:W]
    Z = P[..., 2]
    u_pred = fx * P[..., 0] / Z + cx - 0.5
    v_pred = fy * P[..., 1] / Z + cy - 0.5
    err = np.hypot(u_pred - uu, v_pred - vv)[valido]
    assert err.max() < 0.05, err.max()
    fov_x = math.degrees(2 * math.atan(cx / fx))
    fov_y = math.degrees(2 * math.atan(cy / fy))
    assert abs(fov_x - 89.92) < 0.01, fov_x

    # 2) pixeles de ejemplo
    idx = {v.strip(): k for k, v in nombres.items()}
    filas, puntos_fig = [], []
    Nu = N / np.maximum(np.linalg.norm(N, axis=-1, keepdims=True), 1e-6)
    horizontal = np.abs(Nu @ n) > math.cos(math.radians(15))
    for j, (clase, solo_horizontal) in enumerate(EJEMPLOS, 1):
        k = idx[clase]
        u, v = pixel_tipico(lab, k, horizontal if solo_horizontal else None)
        X, Y, Zp = P[v, u]
        assert abs(fx * X / Zp + cx - 0.5 - u) < 0.05 and abs(fy * Y / Zp + cy - 0.5 - v) < 0.05
        nn = N[v, u] / np.linalg.norm(N[v, u])
        ang = math.degrees(math.acos(np.clip(abs(nn @ n), -1, 1)))
        filas.append(f"{j} & {em.espanol(clase)} & {em.categoria(clase)} & ({u}, {v}) & "
                     f"({coma(X, 2)}; {coma(Y, 2)}; {coma(Zp, 2)}) & {coma(float(np.linalg.norm(P[v, u])), 2)} & "
                     f"{coma(float(altura[v, u]), 2)} & {coma(ang, 0)} \\\\")
        puntos_fig.append((j, u, v))
    (GEN / "tab_pixeles.tex").write_text("\n".join(filas) + "\n", encoding="utf-8")

    # 3) clases presentes: porcentaje de pixeles, categoria y altura mediana sobre el piso
    filas = []
    ids, cuentas = np.unique(lab, return_counts=True)
    for k, c in sorted(zip(ids, cuentas), key=lambda t: -t[1]):
        pct = 100 * c / lab.size
        if pct < 0.5:
            continue
        clase = nombres[int(k)].strip()
        sel = (lab == k) & valido
        h = np.percentile(altura[sel], [10, 50, 90])
        filas.append(f"{clase} & {em.espanol(clase)} & {em.categoria(clase)} & {coma(pct)} & {coma(h[1], 2)} & "
                     f"{coma(h[0], 2)} a {coma(h[2], 2)} \\\\")
    resto = 100 * sum(c for k, c in zip(ids, cuentas) if 100 * c / lab.size < 0.5) / lab.size
    n_resto = sum(1 for k, c in zip(ids, cuentas) if 100 * c / lab.size < 0.5)
    (GEN / "tab_clases.tex").write_text("\n".join(filas) + "\n", encoding="utf-8")

    # 4) cifras sueltas para el texto
    piso = (lab == idx["floor"]) & valido
    techo = (lab == idx["ceiling"]) & valido
    Npiso = N[piso] / np.linalg.norm(N[piso], axis=1, keepdims=True)
    ang_piso = np.degrees(np.arccos(np.clip(Npiso @ n, -1, 1)))
    cifras = {
        "Ancho": str(W), "Alto": str(H), "Fx": coma(fx), "FovX": coma(fov_x, 2), "FovY": coma(fov_y, 1),
        "ErrProy": coma(float(err.max()), 3), "Valido": coma(100 * float(m["valido"].mean())),
        "Zmin": coma(float(Z[valido].min()), 2), "Zmed": coma(float(np.median(Z[valido])), 2),
        "Zmax": coma(float(Z[valido].max()), 2), "AlturaCam": coma(float(d), 2), "RmsPiso": coma(100 * rms, 1),
        "PisoCinco": coma(100 * float(np.mean(np.abs(altura[piso]) < 0.05))),
        "AngPisoMed": coma(float(np.median(ang_piso))), "AngPisoNov": coma(float(np.percentile(ang_piso, 90))),
        "TechoMed": coma(float(np.median(altura[techo])), 2), "NClases": str(len(ids)),
        "NResto": str(n_resto), "PctResto": coma(resto),
        "Nx": coma(float(n[0]), 3), "Ny": coma(float(n[1]), 3), "Nz": coma(float(n[2]), 3),
    }
    # el pixel 1 paso a paso: X = (u + 1/2 - cx) Z / fx, Y = (v + 1/2 - cy) Z / fy
    j, u1, v1 = puntos_fig[0]
    X1, Y1, Z1 = P[v1, u1]
    cifras.update(EjU=str(u1), EjV=str(v1), EjZ=coma(Z1, 3), EjX=coma(X1, 3), EjY=coma(Y1, 3),
                  EjDu=coma(u1 + 0.5 - cx, 1), EjDv=coma(v1 + 0.5 - cy, 1), Cx=coma(cx, 0), Cy=coma(cy, 0))
    # las dos redes se controlan entre si. Para que la prueba no dependa de Mask2Former, el plano se busca de
    # nuevo solo por geometria (el nucleo sin categorias); piso geometrico = a menos de 3 cm de ese plano y con la
    # normal a menos de 10 grados de su vertical. Despues se compara con la etiqueta piso.
    n_g, d_g, metodo_g, _, _ = em.ajustar_piso(P, N, np.zeros_like(cat), valido, hay_normales)
    assert metodo_g.startswith("geometr"), metodo_g
    n_g = n_g / np.linalg.norm(n_g)
    cifras.update(AngPlanos=coma(math.degrees(math.acos(min(1.0, abs(float(n @ n_g))))), 2),
                  DifPlanos=coma(100 * abs(d - d_g), 1))
    geo = valido & (np.abs(P @ n_g + d_g) < 0.03) & horizontal_10(N, n_g)
    cifras.update(GeoConPiso=coma(100 * float((geo & piso).sum() / geo.sum())),
                  PisoConGeo=coma(100 * float((geo & piso).sum() / piso.sum())))
    # tiempos del kernel en la vuelta (info.json de cada foto)
    segs = [json.loads((c / "info.json").read_text(encoding="utf-8"))["segundos"]
            for c in sorted((RAIZ / "resultados").glob("vivo_20261125_*")) if (c / "info.json").exists()]
    cifras.update(SegMin=coma(min(segs), 0), SegMax=coma(max(segs), 0), NSeg=str(len(segs)))
    # regresion del 26-11: la misma foto con el kernel nuevo (Mask2Former primero y recorte de personas)
    reg = RAIZ / "resultados" / "regresion_recorte_896"
    if (reg / "mapas.npz").exists():
        r = dict(np.load(reg / "mapas.npz", allow_pickle=False))
        ir = json.loads((reg / "info.json").read_text(encoding="utf-8"))
        i0 = json.loads((RAIZ / "resultados" / FOTO / "info.json").read_text(encoding="utf-8"))
        assert (r["rgb"] == m["rgb"]).all(), "la regresion tiene que usar la misma foto"
        assert ir["fov_x_dado"] == i0["fov_x_dado"]
        ambos = r["valido"] & m["valido"]
        dif = float(np.nanmax(np.abs(r["puntos"][ambos].astype(np.float64) - m["puntos"][ambos])))
        cifras.update(RegValidosNuevo=f"{int(r['valido'].sum()):,}".replace(",", "\,"),
                      RegValidosViejo=f"{int(m['valido'].sum()):,}".replace(",", "\,"),
                      RegDifValidos=str(int((r["valido"] != m["valido"]).sum())),
                      RegDifCm=coma(100 * dif, 2), RegEtiqDist=str(int((r["etiquetas"] != m["etiquetas"]).sum())),
                      RegPersonasPx=str(int(r["mascara_personas"].sum())),
                      RegSegNuevo=coma(ir["segundos"], 0), RegSegViejo=coma(i0["segundos"], 0),
                      RegFov=coma(ir["fov_x_dado"], 2))
    # prueba de relleno del 26-11, gris contra Telea (experimentos/prueba_relleno.py, con sus mismos umbrales)
    met = RAIZ / "resultados" / "prueba_relleno" / "metricas.json"
    if met.exists():
        sys.path.insert(0, str(RAIZ / "experimentos"))
        import prueba_relleno as pr
        res = json.loads(met.read_text(encoding="utf-8"))
        casos = [(f["nombre"], c, not pr.pasa(c)) for f in res["fotos"] for c in f["casos"]]

        def cuenta(relleno, cond=lambda c: True):
            sel = [ok for _, c, ok in casos if c["relleno"] == relleno and cond(c)]
            return sum(sel), len(sel)

        chico = lambda c: c["frac"] == min(pr.TAMANOS)
        grande = lambda c: c["frac"] > min(pr.TAMANOS)
        (gp, gn), (tp, tn) = cuenta("gris"), cuenta("telea")
        (gcp, gcn), (tcp, tcn) = cuenta("gris", chico), cuenta("telea", chico)
        (ggp, ggn), (tgp, tgn) = cuenta("gris", grande), cuenta("telea", grande)
        reales = sorted(100 * c["frac_real"] for _, c, _ in casos if grande(c))
        resto_g = [c["p95_dz_resto_cm"] for _, c, _ in casos if grande(c) and c["relleno"] == "gris"]
        giro_g = [c["giro_piso_grados"] for _, c, _ in casos
                  if grande(c) and c["relleno"] == "gris" and "giro_piso_grados" in c]
        siempre = [n for n in res["fotos"] if not any(ok for nom, _, ok in casos if nom == n["nombre"])]
        assert len(siempre) == 1, "se espera una sola foto que falla en todos los casos"
        cifras.update(RelGrisPasa=str(gp), RelTeleaPasa=str(tp), RelCasos=str(gn), RelCasosChico=str(gcn),
                      RelGrisChico=str(gcp), RelTeleaChico=str(tcp), RelGrandesPasa=str(ggp + tgp),
                      RelCasosGrande=str(ggn), RelChicoPct=coma(100 * min(pr.TAMANOS), 0),
                      RelGrandeMin=coma(reales[0], 0), RelGrandeMax=coma(reales[-1], 0),
                      RelRestoGrisFallan=str(sum(r > pr.UMBRAL["p95_dz_resto_cm"] for r in resto_g)),
                      RelRestoGrisMax=coma(max(resto_g), 0), RelGiroGrisMax=coma(max(giro_g), 0),
                      RelFotos=str(len(res["fotos"])), RelInferencias=str(len(res["tiempos_s"])),
                      RelSegMed=coma(float(np.median(res["tiempos_s"])), 0),
                      RelFotoMala=siempre[0]["nombre"][-3:])
    # segunda prueba del recorte (experimentos/prueba_relleno_v2.py): persona real pegada, gris, Telea y «después»
    pun = RAIZ / "resultados" / "prueba_relleno_v2" / "puntaje.json"
    if pun.exists():
        filas = json.loads(pun.read_text(encoding="utf-8"))
        met2 = json.loads((pun.parent / "metricas.json").read_text(encoding="utf-8"))
        todas = sorted(q.parent.name for q in (RAIZ / "resultados").glob("vivo_20261125_*/mapas.npz"))
        nums = [todas.index(f["nombre"]) + 1 for f in met2["fotos"]]
        lista = ", ".join(map(str, nums[:-1])) + " y " + str(nums[-1])
        var = {v: [r for r in filas if r["variante"] == v] for v in ("gris", "telea", "despues", "solo no ver", "q80")}
        ambos = lambda r: r["piso_fiable"] and r["piso_fiable_objetivo"]
        con_zona = sorted({r["foto"] for r in var["q80"] if r["zonas_objetivo"] > 0})
        assert len(con_zona) == 1, "se espera una sola foto con zona en la foto limpia"
        pierde = [r for r in var["solo no ver"] if r["foto"] == con_zona[0]]
        assert all(r["zonas"] == 0 for r in pierde), "no ver detrás de la persona ya borra la zona"
        invadidas = sum(bool(r["zonas_invadidas"]) for v in ("gris", "telea", "despues") for r in var[v])
        cifras.update(RelDosFotos=str(len(nums)), RelDosFotosLista=lista, RelDosCasos=str(len(var["gris"])),
                      RelDosInferencias=str(len(met2["tiempos_s"])),
                      RelDosSegMed=coma(float(np.median(met2["tiempos_s"])), 0),
                      RelDosFotoZona=str(todas.index(con_zona[0]) + 1), RelDosZonaCasos=str(len(pierde)),
                      RelDosInvadidas=str(invadidas),
                      RelDosRuidoMax=coma(max(r["falso_libre_m2"] for r in var["q80"]), 2))
        for v, k in (("gris", "Gris"), ("telea", "Telea"), ("despues", "Despues")):
            ok = [r for r in var[v] if ambos(r)]
            cifras.update({f"RelDosGiro{k}": str(sum(r["giro_piso_grados"] > 5 for r in ok)),
                           f"RelDosAlt{k}": coma(max(abs(r["dif_altura_cm"]) for r in ok), 0),
                           f"RelDosAbst{k}": str(sum(not r["piso_fiable"] for r in var[v])),
                           f"RelDosFl{k}": coma(float(np.median([r["falso_libre_m2"] for r in ok])), 2)})
    (GEN / "cifras_cap3.tex").write_text(
        "".join(f"\\newcommand\\Tres{k}{{{v}}}\n" for k, v in cifras.items()), encoding="utf-8")

    # 5) figura: foto con los pixeles de ejemplo, profundidad, cuanto mira hacia arriba, categorias
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Latin Modern Roman", "CMU Serif", "DejaVu Serif"],
                         "font.size": 7.5})
    fig = plt.figure(figsize=(15.5 / 2.54, 7.4 / 2.54))
    gs = fig.add_gridspec(2, 4, height_ratios=[1, 0.2], wspace=0.06, hspace=0.04)
    ax = [fig.add_subplot(gs[0, i]) for i in range(4)]
    abajo = [fig.add_subplot(gs[1, i]) for i in range(4)]
    for a in abajo:
        a.axis("off")
    ax[0].imshow(rgb)
    for j, u, v in puntos_fig:
        ax[0].plot(u, v, "o", ms=9, mfc="white", mec="black", mew=0.8)
        ax[0].text(u, v, str(j), ha="center", va="center", fontsize=6.5)
    zz = np.where(valido, Z, np.nan)
    im1 = ax[1].imshow(zz, cmap="gray_r", vmin=0.5, vmax=5.5)
    arriba = np.where(valido, -N[..., 1] / np.maximum(np.linalg.norm(N, axis=-1), 1e-6), np.nan)
    im2 = ax[2].imshow(arriba, cmap="gray", vmin=-1, vmax=1)
    usadas = [c for c in ["suelo", "estructura", "elevado", "blando", "otro", "persona", "peligro"]
              if (cat == em.CAT[c]).any()]
    paleta = ListedColormap([COLOR_CAT[NOMBRE_CAT[i]] for i in range(8)])
    ax[3].imshow(cat, cmap=paleta, vmin=-0.5, vmax=7.5, interpolation="nearest")
    for a, t in zip(ax, ["(a) Foto y píxeles\nde ejemplo", "(b) Profundidad $Z$\n(MoGe-2)",
                         "(c) Cuánto mira hacia\narriba (MoGe-2)", "(d) Categoría\n(Mask2Former)"]):
        a.set_xticks([]); a.set_yticks([]); a.set_title(t, fontsize=7.5)
    for a, im, lab_cb, ticks in [(abajo[1], im1, "metros", [1, 3, 5]), (abajo[2], im2, "$-n_y$", [-1, 0, 1])]:
        cax = a.inset_axes([0.05, 0.72, 0.9, 0.2])
        cb = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=ticks)
        cb.set_label(lab_cb, fontsize=7, labelpad=1); cb.ax.tick_params(labelsize=6.5, pad=1)
    abajo[3].legend(handles=[Patch(facecolor=COLOR_CAT[c], edgecolor="black", lw=0.4, label=c) for c in usadas],
                    loc="upper center", bbox_to_anchor=(0.5, 1.05), ncol=2, fontsize=6.3, frameon=False,
                    handlelength=1.0, columnspacing=0.6, handletextpad=0.3, labelspacing=0.25)
    fig.savefig(GEN / "fig_foto1.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    print("listo:", {k: cifras[k] for k in ["Fx", "FovY", "ErrProy", "AlturaCam", "PisoCinco", "AngPisoMed",
                                             "TechoMed", "Zmin", "Zmax"]}, "metodo:", metodo)


if __name__ == "__main__":
    main()
