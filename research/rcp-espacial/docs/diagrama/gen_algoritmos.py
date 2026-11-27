"""Figuras de los algoritmos del modo departamento y de los datos publicos, para el informe (solo lee resultados).

    python docs/diagrama/gen_algoritmos.py      # desde la raiz del repo; escribe PNG a 200 dpi en docs/diagrama/gen/

No corre ninguna red, no llama a Kaggle y no modifica modulos del repo: solo importa constantes y funciones puras
(depto.unir, depto.piezas, depto.objetos, publico.hypersim) y lee lo ya guardado en resultados/ y trabajo/.
- fig_depto_evidencia.png: ronda real de la cocina, evidencia de la grilla (depto/unir.py).
- fig_depto_piezas.png:    piezas del depto de Hypersim con dos radios de cierre (depto/piezas.py).
- fig_depto_objetos.png:   observaciones y objetos globales (depto/objetos.py).
- fig_hs_cuadros.png:      cuadros de Hypersim ai_050_003 (foto, distancia, NYU40).
- fig_hm3d_renders.png:    renders de la casa HM3D 00861 (foto, profundidad, instancia).
Cada figura se hace aparte: si faltan sus datos se salta y se dice, y las demas se escriben igual.
"""
import json
import pickle
import sys
import traceback
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import ListedColormap, TwoSlopeNorm  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = Path(__file__).resolve().parent / "gen"
sys.path.insert(0, str(RAIZ))
from depto import objetos, piezas, unir  # noqa: E402
from publico import hypersim  # noqa: E402

DPI = 200
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7, "axes.titlesize": 7.5, "axes.labelsize": 7,
                     "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5,
                     "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
                     "axes.edgecolor": "#444444", "axes.linewidth": 0.6})

ESTADOS = {unir.DESCONOCIDO: ("desconocido", "#f2f2f2"), unir.LIBRE: ("libre", "#a6cee3"),
           unir.OCUPADO: ("ocupado", "#6b6b6b"), unir.PELIGRO: ("peligro", "#d62728")}
CMAP_ESTADO = ListedColormap([ESTADOS[k][1] for k in sorted(ESTADOS)])
CATEGORIAS = {"otro": ("otro", "#7f7f7f"), "blando": ("blando", "#1f77b4"), "elevado": ("elevado", "#ff7f0e"),
              "puerta": ("puerta", "#2ca02c")}

NYU40_ES = {1: "pared", 2: "piso", 3: "gabinete", 4: "cama", 5: "silla", 6: "sofá", 7: "mesa", 8: "puerta",
            9: "ventana", 10: "librero", 11: "cuadro", 12: "mesón", 13: "persiana", 14: "escritorio",
            15: "repisa", 16: "cortina", 17: "cómoda", 18: "cojín", 19: "espejo", 20: "alfombra", 21: "ropa",
            22: "cielo", 23: "libros", 24: "refrigerador", 25: "televisor", 26: "papel", 27: "toalla",
            28: "cortina de ducha", 29: "caja", 30: "pizarra", 31: "persona", 32: "velador", 33: "inodoro",
            34: "lavamanos", 35: "lámpara", 36: "tina", 37: "bolso", 38: "otra estructura", 39: "otro mueble",
            40: "otro objeto"}


# ---------------------------------------------------------------- utilidades

def coma(x, d=1):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",") if abs(x) >= 1000 else f"{x:.{d}f}".replace(".", ",")


def fmt_coma(x, pos=None):
    s = f"{x:g}".replace(".", ",")
    return s.replace("-", "−")


FORMATO = FuncFormatter(fmt_coma)


def ejes_metros(ax, extent, etiquetas=True):
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect("equal")
    ax.xaxis.set_major_formatter(FORMATO)
    ax.yaxis.set_major_formatter(FORMATO)
    ax.tick_params(length=2, width=0.5)
    if etiquetas:
        ax.set_xlabel("x (m)")
        ax.set_ylabel("y (m)")


def barra(fig, ax, im, etiqueta, ticks=None):
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
    cb.ax.yaxis.set_major_formatter(FORMATO)
    cb.ax.tick_params(length=2, width=0.5, labelsize=6)
    cb.outline.set_linewidth(0.5)
    cb.set_label(etiqueta, fontsize=6.5)
    if ticks is not None:
        cb.set_ticks(ticks)
    return cb


def rotulo(ax, letra, texto):
    ax.set_title(f"({letra}) {texto}", loc="left", fontsize=7.5)


def guardar(fig, nombre, claves):
    SALIDA.mkdir(parents=True, exist_ok=True)
    ruta = SALIDA / nombre
    fig.savefig(ruta, dpi=DPI, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)
    print(f"[ok] {ruta}")
    for c in claves:
        print(f"     {c}")


def extent_de(origen, forma):
    x0, y0, celda = float(origen[0]), float(origen[1]), float(origen[2])
    ny, nx = forma
    return (x0, x0 + nx * celda, y0, y0 + ny * celda), x0, y0, celda


# ---------------------------------------------------------------- 1. evidencia de la cocina

def fig_evidencia():
    base = RAIZ / "resultados" / "depto_ronda_cocina"
    z = np.load(base / "grilla.npz")
    est, L, nl, no = z["estado"], z["L"], z["n_libre"], z["n_ocupado"]
    ext, x0, y0, celda = extent_de(z["origen"], est.shape)
    assert abs(celda - unir.CELDA) < 1e-9, "la celda guardada no es unir.CELDA"
    a = celda * celda

    cams = None
    pj = base / "poses.json"
    if pj.exists():
        try:
            fotos = json.loads(pj.read_text(encoding="utf-8"))["fotos"]
            cams = np.array([np.asarray(v["pose_camara_a_comun"], float)[:3, 3] for v in fotos.values()])
        except (KeyError, ValueError, TypeError):
            cams = None

    fig, axs = plt.subplots(2, 2, figsize=(6.4, 6.3), constrained_layout=True)
    kw = dict(origin="lower", extent=ext, interpolation="nearest")
    paneles = [
        (axs[0, 0], "a", "Fotos que vieron libre", nl, dict(cmap="Blues", vmin=0, vmax=max(1, nl.max())), "fotos"),
        (axs[0, 1], "b", "Fotos que vieron ocupado", no, dict(cmap="Greys", vmin=0, vmax=max(1, no.max())), "fotos"),
        (axs[1, 0], "c", "Log-odds $L$ (libre $-1$, ocupado $+2$)", L,
         dict(cmap="RdBu_r", norm=TwoSlopeNorm(0.0, unir.L_MIN, unir.L_MAX)), "$L$"),
    ]
    for ax, letra, titulo, dato, opt, etq in paneles:
        im = ax.imshow(dato, **kw, **opt)
        if etq == "fotos":
            barra(fig, ax, im, etq, ticks=range(0, int(dato.max()) + 1, max(1, int(dato.max()) // 5)))
        else:
            barra(fig, ax, im, etq, ticks=[unir.L_MIN, -3, 0, 4, unir.L_MAX])
        rotulo(ax, letra, titulo)
        ejes_metros(ax, ext)
    ax = axs[1, 1]
    ax.imshow(est, cmap=CMAP_ESTADO, vmin=0, vmax=3, **kw)
    rotulo(ax, "d", "Estado final")
    ejes_metros(ax, ext)
    leyenda = [Patch(facecolor=ESTADOS[k][1], edgecolor="#444444", linewidth=0.5, label=ESTADOS[k][0])
               for k in sorted(ESTADOS)]
    if cams is None:
        ax.legend(handles=leyenda, loc="upper left", frameon=True, framealpha=0.95, borderpad=0.4)
    else:
        for ax in axs.ravel():
            ax.plot(cams[:, 0], cams[:, 1], "^", ms=3.2, mfc="white", mec="black", mew=0.6, ls="none")
        axs[1, 1].plot([], [], "^", ms=3.2, mfc="white", mec="black", mew=0.6, ls="none", label="cámara")
        axs[1, 1].legend(loc="upper left", frameon=True, framealpha=0.95, borderpad=0.4,
                         handles=leyenda
                         + [plt.Line2D([], [], marker="^", ms=3.2, mfc="white", mec="black", mew=0.6, ls="none",
                                       label="cámara")])
    vista1 = int(((nl + no) == 1).sum())
    claves = [f"celda = {coma(celda * 100, 0)} cm; grilla {est.shape[1]}x{est.shape[0]} celdas; origen "
              f"({coma(x0, 2)}; {coma(y0, 2)}) m",
              "m2 por estado: " + "; ".join(f"{ESTADOS[k][0]} {coma(float((est == k).sum()) * a, 2)}"
                                           for k in sorted(ESTADOS)),
              f"celdas vistas por una sola foto: {vista1} ({coma(vista1 * a, 2)} m2)",
              f"celdas con alguna foto: {int(((nl + no) > 0).sum())}; con conflicto (libre y ocupado): "
              f"{int(((nl > 0) & (no > 0)).sum())}; max fotos libre {int(nl.max())}, ocupado {int(no.max())}",
              f"camaras dibujadas: {0 if cams is None else len(cams)}"]
    guardar(fig, "fig_depto_evidencia.png", claves)


# ---------------------------------------------------------------- 2. piezas del depto de Hypersim

def fig_piezas():
    base = RAIZ / "resultados" / "depto_hs_050_003"
    z = np.load(base / "grafo_grillas.npz")
    est, pared, reg_guardada = z["estado"], z["pared"].astype(bool), z["region"]
    ext, x0, y0, celda = extent_de(z["origen"], est.shape)
    a = celda * celda
    r_def, n_def = piezas.regiones(est, pared, celda)                  # radio = CIERRE_PUERTA
    r_055, n_055 = piezas.regiones(est, pared, celda, radio=0.55)
    n_guardado = int(reg_guardada.max())

    def areas(r, n):
        return [float((r == i).sum()) * a for i in range(1, n + 1)]

    ar_def, ar_055 = areas(r_def, n_def), areas(r_055, n_055)
    orden = np.argsort(ar_055)[::-1]                                    # la mayor es la 1, para la leyenda

    fig, axs = plt.subplots(2, 2, figsize=(6.4, 5.5), constrained_layout=True)
    kw = dict(origin="lower", extent=ext, interpolation="nearest")
    ax = axs[0, 0]
    rgba = CMAP_ESTADO(est.astype(float) / 3.0)
    rgba[pared] = (0, 0, 0, 1)
    ax.imshow(rgba, **kw)
    rotulo(ax, "a", "Estado y muro")
    ejes_metros(ax, ext)
    ax.legend(handles=[Patch(facecolor=ESTADOS[k][1], edgecolor="#444444", linewidth=0.5, label=ESTADOS[k][0])
                       for k in sorted(ESTADOS) if (est == k).any()]
              + [Patch(facecolor="black", label="muro")], loc="upper left", frameon=True, framealpha=0.95,
              borderpad=0.4)

    colores = plt.get_cmap("tab10")

    def pintar(ax, r, n, ar, orden_=None):
        rgba = np.ones(r.shape + (4,))
        rgba[:] = (1, 1, 1, 1)
        orden_ = list(range(n)) if orden_ is None else list(orden_)
        etiquetas = []
        for rango, i in enumerate(orden_):
            rgba[r == i + 1] = colores(rango % 10)
            etiquetas.append(Patch(facecolor=colores(rango % 10), label=f"pieza {rango + 1}: {coma(ar[i])} m²"))
        rgba[pared] = (0, 0, 0, 1)
        ax.imshow(rgba, **kw)
        ejes_metros(ax, ext)
        return etiquetas

    et = pintar(axs[0, 1], r_def, n_def, ar_def)
    rotulo(axs[0, 1], "b", f"Radio de cierre {coma(piezas.CIERRE_PUERTA, 2)} m: {n_def} región" +
           ("" if n_def == 1 else "es"))
    axs[0, 1].legend(handles=et, loc="upper left", frameon=True, framealpha=0.95, borderpad=0.4)
    et = pintar(axs[1, 0], r_055, n_055, ar_055, orden)
    rotulo(axs[1, 0], "c", f"Radio de cierre {coma(0.55, 2)} m: {n_055} regiones")
    axs[1, 0].legend(handles=et, loc="upper left", frameon=True, framealpha=0.95, borderpad=0.4)

    ax = axs[1, 1]                       # panel de lectura: que cambia entre (b) y (c)
    ax.axis("off")
    ax.text(0.0, 1.0,
            "Semillas: dominio observado a más de\n"
            "un radio de cualquier muro, en componentes\n"
            f"de al menos {coma(piezas.SEMILLA_MIN_M2, 0)} m². Cada semilla crece\n"
            "por el dominio hasta cubrirlo.\n\n"
            f"Radio {coma(piezas.CIERRE_PUERTA, 2)} m: cierra los vanos de hasta\n"
            f"{coma(2 * piezas.CIERRE_PUERTA, 2)} m. Los pasos de este departamento\n"
            "son más anchos: quedan abiertos y todo\n"
            "se funde en una región.\n"
            f"Radio {coma(0.55, 2)} m: cierra hasta {coma(2 * 0.55, 1)} m; los pasos\n"
            "quedan cerrados y nacen tres piezas.",
            va="top", ha="left", fontsize=7, linespacing=1.35, transform=ax.transAxes)
    claves = [f"celda {coma(celda * 100, 0)} cm; grilla {est.shape[1]}x{est.shape[0]}; origen "
              f"({coma(x0, 2)}; {coma(y0, 2)}) m; CIERRE_PUERTA = {piezas.CIERRE_PUERTA} m",
              f"regiones guardadas en el npz (campo 'region'): {n_guardado}",
              f"regiones recalculadas con radio {piezas.CIERRE_PUERTA}: {n_def}; areas m2: "
              + ", ".join(coma(v, 1) for v in ar_def),
              f"regiones recalculadas con radio 0,55: {n_055}; areas m2 (de mayor a menor): "
              + ", ".join(coma(ar_055[i], 1) for i in orden),
              "esperado por el informe: 3 piezas de 79,1; 17,2 y 8,2 m2 -> "
              + ("COINCIDE" if n_055 == 3 and np.allclose(sorted(ar_055)[::-1], [79.1, 17.2, 8.2], atol=0.06)
                 else "NO COINCIDE (no se fuerza)"),
              f"muro: {int(pared.sum())} celdas; observado (libre+ocupado+peligro): {int((est > 0).sum())} celdas "
              f"({coma(float((est > 0).sum()) * a, 1)} m2)"]
    guardar(fig, "fig_depto_piezas.png", claves)


# ---------------------------------------------------------------- 3. objetos del depto de Hypersim

def fig_objetos():
    base = RAIZ / "resultados" / "depto_hs_050_003"
    with open(base / "objetos_obs.pkl", "rb") as f:
        pk = pickle.load(f)
    obs = pk["observaciones"]
    grafo = json.loads((base / "grafo_depto.json").read_text(encoding="utf-8"))
    nodos = [n for n in grafo["nodos"] if n.get("tipo") == "objeto"]
    g = np.load(base / "grafo_grillas.npz")
    pared = g["pared"].astype(bool)
    ext, x0, y0, celda = extent_de(g["origen"], pared.shape)

    # vóxel -> metros: centro = (índice + 0,5) * VOXEL, con origen en 0 del marco común (objetos.objeto_global)
    cen = np.array([((o.vox + 0.5) * objetos.VOXEL).mean(0) for o in obs])
    cat = np.array([o.categoria for o in obs])
    conf = np.array([bool(n["confirmado"]) for n in nodos])
    n_fotos = np.array([n["n_fotos"] for n in nodos])

    fig, axs = plt.subplots(1, 2, figsize=(6.6, 3.9), constrained_layout=True, sharey=True)
    fondo = np.ones(pared.shape + (4,))
    fondo[pared] = (0.8, 0.8, 0.8, 1)
    for ax in axs:
        ax.imshow(fondo, origin="lower", extent=ext, interpolation="nearest", zorder=0)
        ejes_metros(ax, ext)
    ax = axs[0]
    for k, (nombre, color) in CATEGORIAS.items():
        m = cat == k
        ax.scatter(cen[m, 0], cen[m, 1], s=3, c=color, alpha=0.25, linewidths=0, zorder=2, rasterized=True,
                   label=f"{nombre} ({int(m.sum())})")
    leg = ax.legend(loc="upper left", frameon=True, framealpha=0.95, markerscale=2.5, borderpad=0.4,
                    title="categoría", title_fontsize=6.5)
    for h in leg.legend_handles:
        h.set_alpha(1)
    rotulo(ax, "a", f"{len(obs)} observaciones (centro)".replace(" ", ""))
    ax = axs[1]
    for n, c in zip(nodos, conf):
        cx, cy = n["centro"][:2]
        dx, dy = n["dims_m"][:2]
        if c:
            ax.add_patch(Rectangle((cx - dx / 2, cy - dy / 2), dx, dy, facecolor=(0.27, 0.27, 0.27, 0.16), edgecolor=(0, 0, 0, 0.8),
                                   linewidth=0.4, zorder=3))
        else:
            ax.add_patch(Rectangle((cx - dx / 2, cy - dy / 2), dx, dy, facecolor="none", edgecolor="#d62728",
                                   linewidth=0.5, linestyle=(0, (2, 1)), zorder=3))
    cc = np.array([n["centro"][:2] for n in nodos])
    ax.scatter(cc[conf, 0], cc[conf, 1], s=3, c="black", linewidths=0, zorder=4)
    ax.scatter(cc[~conf, 0], cc[~conf, 1], s=3, c="#d62728", linewidths=0, zorder=4)
    ax.legend(handles=[Patch(facecolor=(0.27, 0.27, 0.27, 0.3), edgecolor="black",
                             label=f"confirmado, ≥ 2 fotos ({int(conf.sum())})"),
                       Patch(facecolor="none", edgecolor="#d62728", linestyle=(0, (2, 1)),
                             label=f"no confirmado, 1 foto ({int((~conf).sum())})")],
              loc="upper left", frameon=True, framealpha=0.95, borderpad=0.4)
    rotulo(ax, "b", f"{len(nodos)} objetos globales (huella)")
    axs[1].set_ylabel("")
    claves = [f"observaciones: {len(obs)}; por categoria: " +
              ", ".join(f"{k} {int((cat == k).sum())}" for k in CATEGORIAS) +
              f"; vox -> m: (indice + 0,5) * {coma(objetos.VOXEL, 2)} m, origen en 0",
              f"objetos globales: {len(nodos)} (en el pkl: {len(pk['globales'])}); confirmados {int(conf.sum())}; "
              f"no confirmados {int((~conf).sum())}; fotos por objeto: mediana {coma(float(np.median(n_fotos)), 1)}, "
              f"max {int(n_fotos.max())}",
              f"rango de centros de observaciones: x {coma(cen[:, 0].min(), 1)} a {coma(cen[:, 0].max(), 1)} m, "
              f"y {coma(cen[:, 1].min(), 1)} a {coma(cen[:, 1].max(), 1)} m",
              "esperado por el informe: 290 objetos, 183 confirmados -> "
              + ("COINCIDE" if len(nodos) == 290 and int(conf.sum()) == 183 else "NO COINCIDE")]
    guardar(fig, "fig_depto_objetos.png", claves)


# ---------------------------------------------------------------- 4. cuadros de Hypersim

def fig_cuadros(escena="ai_050_003", camaras=("cam_00", "cam_01", "cam_02", "cam_03")):
    if not (hypersim.DATOS / escena / "images").exists():
        print(f"[salto] fig_hs_cuadros.png: no hay {hypersim.DATOS / escena}")
        return
    elegidos = []
    for cam in camaras:
        try:
            ks = hypersim.cuadros_disponibles(escena, cam)
        except OSError:
            ks = []
        if ks:
            k = ks[len(ks) // 2]
            try:
                elegidos.append((cam, k, hypersim.cuadro(escena, cam, k)))
            except (OSError, KeyError, ImportError) as e:
                print(f"[aviso] {cam} cuadro {k}: {e}")
    if len(elegidos) < 3:
        print("[salto] fig_hs_cuadros.png: menos de 3 cuadros legibles en disco")
        return
    presentes = sorted({int(v) for _, _, (_, _, s, _) in elegidos for v in np.unique(s) if v > 0})
    rng = np.random.default_rng(7)
    paleta = rng.permutation(plt.get_cmap("tab20")(np.linspace(0, 1, 20))[:, :3].tolist() +
                             plt.get_cmap("Set3")(np.linspace(0, 1, 12))[:, :3].tolist() +
                             plt.get_cmap("Dark2")(np.linspace(0, 1, 8))[:, :3].tolist())
    color_de = {c: paleta[i % len(paleta)] for i, c in enumerate(range(1, 41))}
    lut = np.zeros((41, 3))
    lut[0] = (0.1, 0.1, 0.1)
    for c in range(1, 41):
        lut[c] = color_de[c]

    n = len(elegidos)
    fig, axs = plt.subplots(n, 3, figsize=(6.6, 1.55 * n + 0.9), constrained_layout=True)
    claves = []
    for i, (cam, k, (rgb, dist, sem, _)) in enumerate(elegidos):
        axs[i, 0].imshow(rgb)
        axs[i, 0].set_title(f"foto ({cam.replace('_', ' ')}, cuadro {k})" if i == 0 else
                            f"{cam.replace('_', ' ')}, cuadro {k}", fontsize=6.5)
        d = np.where(np.isfinite(dist), dist, np.nan)
        vmax = float(np.nanpercentile(d, 99))
        im = axs[i, 1].imshow(d, cmap="gray", vmin=0, vmax=vmax)
        barra(fig, axs[i, 1], im, "m")
        axs[i, 1].set_title("distancia" if i == 0 else "", fontsize=6.5)
        idx = np.where(sem > 0, sem, 0).astype(int)
        axs[i, 2].imshow(lut[idx])
        axs[i, 2].set_title("etiquetas NYU40" if i == 0 else "", fontsize=6.5)
        for ax in axs[i]:
            ax.set_xticks([])
            ax.set_yticks([])
            for s in ax.spines.values():
                s.set_linewidth(0.4)
        claves.append(f"{cam} cuadro {k}: {rgb.shape[1]}x{rgb.shape[0]} px; distancia {coma(float(np.nanmin(d)), 2)} a "
                      f"{coma(float(np.nanmax(d)), 1)} m (p99 {coma(vmax, 1)}); sin etiqueta "
                      f"{coma(100 * float((sem <= 0).mean()), 1)} %")
    fig.legend(handles=[Patch(facecolor=color_de[c], edgecolor="#444444", linewidth=0.3,
                              label=f"{c} {NYU40_ES[c]}") for c in presentes],
               loc="outside lower center", ncol=6, frameon=False, fontsize=6, handlelength=1.0, columnspacing=1.0)
    claves.append("clases NYU40 presentes: " + ", ".join(f"{c} {NYU40_ES[c]}" for c in presentes))
    guardar(fig, "fig_hs_cuadros.png", claves)


# ---------------------------------------------------------------- 5. renders de HM3D

def fig_hm3d(escena="00861_fotos", n_filas=4, rumbo="090"):
    base = RAIZ / "trabajo" / "hm3d" / escena
    carpetas = sorted(p for p in base.glob("*/") if (p / "info.json").exists()) if base.exists() else []
    if not carpetas:
        print(f"[salto] fig_hm3d_renders.png: no hay renders en {base}")
        return
    infos = {p: json.loads((p / "info.json").read_text(encoding="utf-8")) for p in carpetas}
    # una carpeta por pieza distinta, con el rumbo pedido, de plantas y piezas variadas
    por_pieza = {}
    for p, i in infos.items():
        if p.name.endswith(f"_{rumbo}") and i["pieza"] not in por_pieza:
            por_pieza[i["pieza"]] = p
    preferidas = ["living 1", "cocina 2", "dormitorio 2", "baño 2"]
    nombres = [n for n in preferidas if n in por_pieza]
    nombres += [n for n in por_pieza if n not in nombres]
    elegidas = [por_pieza[n] for n in nombres[:n_filas]]
    if len(elegidas) < 3:
        print("[salto] fig_hm3d_renders.png: menos de 3 piezas distintas")
        return
    n = len(elegidas)
    fig, axs = plt.subplots(n, 3, figsize=(6.6, 1.55 * n + 0.2), constrained_layout=True)
    rng = np.random.default_rng(11)
    from PIL import Image
    claves = []
    for r, p in enumerate(elegidas):
        i = infos[p]
        foto = np.asarray(Image.open(p / "foto.jpg").convert("RGB"))
        prof = np.load(p / "profundidad.npy").astype(np.float32)
        inst = np.asarray(Image.open(p / "instancia.png"))
        prof = np.where(np.isfinite(prof) & (prof > 0), prof, np.nan)
        axs[r, 0].imshow(foto)
        axs[r, 0].set_title(f"{i['pieza']}, planta {i['planta']}", fontsize=7, loc="left")
        vmax = float(np.nanpercentile(prof, 99))
        im = axs[r, 1].imshow(prof, cmap="gray", vmin=0, vmax=vmax)
        barra(fig, axs[r, 1], im, "m")
        ids = np.unique(inst)
        tabla = rng.uniform(0.15, 0.95, (len(ids), 3))
        tabla[ids == 0] = (0.1, 0.1, 0.1)                       # 0 = sin objeto
        axs[r, 2].imshow(tabla[np.searchsorted(ids, inst)])
        if r == 0:
            axs[r, 1].set_title("profundidad", fontsize=6.5)
            axs[r, 2].set_title("instancia", fontsize=6.5)
        for ax in axs[r]:
            ax.set_xticks([])
            ax.set_yticks([])
            for s in ax.spines.values():
                s.set_linewidth(0.4)
        claves.append(f"{p.name} ({i['pieza']}, planta {i['planta']}): {foto.shape[1]}x{foto.shape[0]} px; "
                      f"profundidad {coma(float(np.nanmin(prof)), 2)} a {coma(float(np.nanmax(prof)), 1)} m "
                      f"(p99 {coma(vmax, 1)}); {int((ids > 0).sum())} instancias; sin objeto "
                      f"{coma(100 * float((inst == 0).mean()), 1)} %")
    guardar(fig, "fig_hm3d_renders.png", claves)


def cifras_depto():
    """Cifras del modo departamento para el texto (gen/cifras_depto.tex): registro, unión y objetos. Nada a mano."""
    import json
    from collections import Counter
    import pickle
    d = RAIZ / "resultados" / "depto_ronda_cocina"
    ev = json.loads((d / "evaluacion.json").read_text(encoding="utf-8"))
    reg = json.loads((d / "registro.json").read_text(encoding="utf-8"))
    un = json.loads((d / "unir.json").read_text(encoding="utf-8"))
    pr = ev["modos"][ev["elegido"]]["prueba_ronda"]
    giro = ev["giroscopio"]["cierre_grilla"]
    obs = pickle.load(open(RAIZ / "resultados" / "depto_hs_050_003" / "objetos_obs.pkl", "rb"))
    lista = next(v for v in obs.values() if isinstance(v, list) and v and hasattr(v[0], "vox"))
    cats = Counter(o.categoria for o in lista)
    r, c = un["resumen"], un["conflictos"]
    m = {
        "RgFotos": len(ev["fotos"]), "RgModo": ev["elegido"], "RgKernelSeg": coma(reg["segundos"], 1),
        "RgModoSeg": coma(reg["tiempos"][ev["elegido"]], 1), "RgGiroMax": coma(pr["giro_max_error"], 1),
        "RgCierreErr": coma(pr["cierre"]["error"], 1), "RgCierreGiro": coma(pr["cierre"]["giro"], 1),
        "RgCierreCel": coma(pr["cierre"]["giro_celular"], 1),
        "RgAlturaRango": coma(100 * pr["altura_rango_m"], 0), "RgAlturaMoge": coma(100 * pr["altura_vs_moge_mediana_m"], 1),
        "RgBordeMA": coma(pr["cierre_grilla"]["borde_p90_m"], 2), "RgBordeGiro": coma(giro["borde_p90_m"], 2),
        "RgAcuerdoMA": coma(100 * pr["cierre_grilla"]["acuerdo"], 0), "RgAcuerdoGiro": coma(100 * giro["acuerdo"], 0),
        "RgUmbralGiro": coma(float(ev["pase"]["giro_vecinos_grados"]), 0),
        "RgAreaMA": coma(pr["cierre_grilla"]["area_m2"], 2), "RgAreaGiro": coma(giro["area_m2"], 2),
        "RgCentros": coma(pr["centros_vs_pivote_mediana_m"], 2), "RgPasa": "sí" if pr["pasa"] else "no",
        "RgSegInstalar": coma(reg["tiempos"]["instalar"], 1), "RgSegPesos": coma(reg["tiempos"]["pesos"], 1),
        "UnLibre": coma(r["libre_m2"], 2), "UnOcupado": coma(r["ocupado_m2"], 2), "UnPeligro": coma(r["peligro_m2"], 2),
        "UnDesconocido": coma(r["desconocido_m2"], 1), "UnUnaFoto": coma(r["vista_una_sola_foto_m2"], 2),
        "UnConflictos": f"{c['celdas']:,}".replace(",", "\\,"), "UnConfLibre": c["quedaron"]["libre"],
        "UnConfOcupado": c["quedaron"]["ocupado"], "UnConfDesc": c["quedaron"]["desconocido"],
        "UnConfPeligro": c["quedaron"]["peligro"], "UnVceroLibre": coma(un["v0_giroscopio"]["libre_m2"], 2),
        "UnZonas": len(un["zonas"]),
        "HsObsOtro": f"{cats.get('otro', 0):,}".replace(",", "\\,"), "HsObsBlando": f"{cats.get('blando', 0):,}".replace(",", "\\,"),
        "HsObsElevado": cats.get("elevado", 0), "HsObsPuerta": cats.get("puerta", 0),
    }
    # la tabla de la prueba de la ronda: giro de MapAnything entre fotos vecinas contra el rumbo del celular
    def signo(x):                                  # el signo menos de verdad, no un guion
        return "$" + f"{x:+.1f}".replace(".", "{,}") + "$"
    filas = [f"{a}--{b} & {coma(q['giro'], 1)} & {coma(q['giro_celular'], 1)} & {signo(q['error'])}" + r" \\"
             for q in pr["pares"] + [pr["cierre"]] for a, b in [q["par"]]]
    (SALIDA / "tab_ronda_pares.tex").write_text(
        "% generado por gen_algoritmos.py (cifras_depto): no editar a mano\n" + "\n".join(filas) + "\n",
        encoding="utf-8")
    out = ["% generado por gen_algoritmos.py (cifras_depto): no editar a mano"]
    out += [f"\\newcommand*\\{k}{{{v}}}" for k, v in m.items()]
    (SALIDA / "cifras_depto.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("[ok]", SALIDA / "cifras_depto.tex")
    for k, v in m.items():
        print(f"     {k} = {v}")


def extractos_orquestador():
    """Textos literales para el capítulo del orquestador: el log de llama-server, tres preguntas del banco y una
    respuesta de Qwen. Solo se cortan las líneas para que quepan; no se edita nada."""
    import json
    import textwrap
    ancho = 104
    log = (RAIZ / "resultados" / "qwen_linea_base" / "llama-server.log").read_text(encoding="utf-8").splitlines()
    elegidas = [4, 6, 7, 10, 13, 16, 17, 20, 28, 29, 30]          # renglones del log (1 = el primero)
    import re
    # se acorta el prefijo que repite cada renglón de tiempos y se juntan los espacios; el resto, literal
    lineas = [re.sub(" {2,}", " ", log[k - 1].replace("I slot print_timing: id  0 | task 0 | ", "slot 0: "))
              for k in elegidas]
    lineas = [ln if len(ln) <= ancho else ln[:ancho - 1] + "…" for ln in lineas]
    (SALIDA / "qwen_log.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("[ok]", SALIDA / "qwen_log.txt")

    banco = [json.loads(x) for x in (RAIZ / "resultados" / "banco_grafo" / "hm3d_00861" / "banco.jsonl")
             .read_text(encoding="utf-8").splitlines()]
    por_id = {p["id"]: p for p in banco}
    out = []
    for pid in ("hm3d_00861:zona_rcp:1", "hm3d_00861:ruta:1", "hm3d_00861:contar:1"):
        p = por_id[pid]
        gold = {k: v for k, v in p["gold"].items() if k not in ("conexiones", "vecinas")}  # la ruta trae la casa
        for etiqueta, valor in (("pregunta", p["texto"]), ("formato", p["formato"]),
                                ("aceptada", json.dumps(gold, ensure_ascii=False)), ("trivial", p["trivial"])):
            out += textwrap.wrap(f"{etiqueta:9s} {valor}", ancho, subsequent_indent=" " * 10)
        out.append("")
    (SALIDA / "banco_ejemplos.txt").write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    print("[ok]", SALIDA / "banco_ejemplos.txt")

    resp = [json.loads(x) for x in (RAIZ / "resultados" / "qwen_linea_base" / "respuestas.jsonl")
            .read_text(encoding="utf-8").splitlines()]
    r = next(a for a in resp if a["id"] == "hm3d_00861:ruta:1" and a["modo"] == "pensar")
    texto = r["respuesta"].strip()
    lineas = []
    for parrafo in texto.splitlines():
        lineas += textwrap.wrap(parrafo, ancho) or [""]
    (SALIDA / "qwen_respuesta_ruta.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("[ok]", SALIDA / "qwen_respuesta_ruta.txt", len(lineas), "renglones")


def main():
    fallos = 0
    for f in (fig_evidencia, fig_piezas, fig_objetos, fig_cuadros, fig_hm3d, cifras_depto, extractos_orquestador):
        try:
            f()
        except Exception:                      # una figura rota no tumba a las demas
            fallos += 1
            print(f"[error] {f.__name__}")
            traceback.print_exc()
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
