"""Figuras propias del paper (docs/paper/fig/). No corre redes: lee lo que dejaron Kaggle y el núcleo.

    python docs/paper/figuras.py            # desde la raíz del repo

- t_foto.jpg, t_seg.jpg, t_prof.jpg: una vista de la casa HM3D 00861, las categorías de Mask2Former y la
  profundidad de MoGe-2 (paneles de la figura de portada).
- t_plano.png: la planta 0 con piezas, zonas de RCP y vanos (el modelo del mundo).
- t_demo.png: el paro de la demo sobre esa planta, con las rutas del protocolo.
- fig_revision.pdf: las tres versiones de la revisión en código (resultados/evaluador).
- fig_vigencia.pdf: cuánto dura una propuesta, contra la latencia medida del protocolo y del orquestador.

Las vistas de HM3D son información derivada del conjunto de Matterport: uso académico no comercial, con
atribución y enlace al acuerdo (ver AVISO_DATOS.md).
"""
import json
import pickle
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

RAIZ = Path(__file__).resolve().parents[2]
FIG = Path(__file__).resolve().parent / "fig"
RES = RAIZ / "resultados"
sys.path.insert(0, str(RAIZ))

VISTA = "hm_00861_p0_015_090"
AZUL, NARANJA, VERDE, ROJO, CELESTE = "#1d4ed8", "#b45309", "#15803d", "#dc2626", "#0e7490"
plt.rcParams.update({"font.family": "serif", "font.size": 8, "pdf.fonttype": 42,
                     "mathtext.fontset": "stix", "font.serif": ["TeX Gyre Termes", "Times New Roman", "DejaVu Serif"]})


def coma(x, d=1):
    return f"{x:.{d}f}".replace(".", ",")


def portada_vista():
    from publico import comparar_redes as cr
    redes = RES / "hm3d_00861_redes"
    vistas = json.loads((redes / "vistas.json").read_text(encoding="utf-8"))
    z = np.load(redes / f"vista_{vistas.index(VISTA):03d}.npz")
    rgb = np.asarray(Image.open(RAIZ / "trabajo" / "hm3d" / "00861_fotos" / VISTA / "foto.jpg").convert("RGB"))
    Image.fromarray(rgb).save(FIG / "t_foto.jpg", quality=90)
    cat = cr._cat_ade(json.loads((redes / "nombres_clases.json").read_text(encoding="utf-8")))
    lut = np.full(max(cat) + 2, 7, np.int64)
    for k, v in cat.items():
        lut[k] = v
    et = z["etiquetas"].astype(np.int64)
    Image.fromarray(cr._pintar(np.where(et >= 0, lut[np.clip(et, 0, None)], 0), rgb)).save(FIG / "t_seg.jpg",
                                                                                         quality=90)
    prof = np.where(z["valido"], z["z"].astype(np.float64), np.nan)
    lo, hi = np.nanpercentile(prof, [2, 98])
    col = plt.get_cmap("viridis_r")(np.clip((prof - lo) / (hi - lo), 0, 1))[..., :3]
    col[~z["valido"]] = 1.0
    Image.fromarray((255 * col).astype(np.uint8)).save(FIG / "t_prof.jpg", quality=90)


def _fondo(gr, color=True):
    img = np.ones(gr["reg"].shape + (3,))
    paleta = plt.get_cmap("tab20")
    if color:
        for j in range(1, len(gr["regs"]) + 1):
            img[gr["reg"] == j] = np.array(paleta((j - 1) % 20)[:3]) * 0.38 + 0.62
    else:
        img[gr["reg"] > 0] = 0.94
        r = gr["reg"]
        borde = np.zeros(r.shape, bool)
        borde[:-1] |= (r[:-1] != r[1:]) & (r[:-1] > 0) & (r[1:] > 0)
        borde[:, :-1] |= (r[:, :-1] != r[:, 1:]) & (r[:, :-1] > 0) & (r[:, 1:] > 0)
        img[borde] = 0.78
    img[gr["obst"]] = 0.60
    img[gr["peligro"]] = (0.85, 0.25, 0.2)
    g = gr["g"]
    return img, [g.x0, g.x0 + g.nx * 0.05, g.y0, g.y0 + g.ny * 0.05]


def _zonas(ax, v, fuerte=None, alfa=0.35):
    for z in v["zonas"]:
        if z["planta"] != 0:
            continue
        e = np.array(z["esquinas"] + z["esquinas"][:1])
        f = fuerte is None or z["id"] == fuerte
        ax.fill(e[:, 0], e[:, 1], color="#06b6d4", alpha=alfa if f else 0.10)
        ax.plot(e[:, 0], e[:, 1], color=CELESTE, lw=1.3 if f else 0.5)
        ax.text(*z["centro"], z["id"], fontsize=10, weight="bold" if f else "normal", color=CELESTE, ha="center",
                va="center")


def _nombres(ax, v, arbol, **kw):
    for p in v["piezas"]:
        if p["planta"] != 0:
            continue
        cs = [x["centro"] for x in arbol["nodos"] if x["tipo"] == "area" and x["pieza"] == p["nombre"]]
        if cs:
            c = np.mean(cs, 0)
            ax.text(c[0], c[1] + 0.45, p["nombre"], ha="center", **kw)


LIMITES = (-11.9, 2.3, -9.1, 1.3)


def _guardar(fig, ax, nombre):
    ax.set_xlim(*LIMITES[:2])
    ax.set_ylim(*LIMITES[2:])
    ax.set_aspect("equal")
    ax.axis("off")
    # barra de escala de 2 m
    ax.plot([-11.4, -9.4], [-8.75, -8.75], color="black", lw=1.6, solid_capstyle="butt")
    ax.text(-10.4, -8.6, "2 m", fontsize=10, ha="center", va="bottom")
    fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(FIG / nombre, dpi=260)
    plt.close(fig)


def portada_planos():
    v = pickle.loads((RAIZ / "trabajo" / "demo_orquestador" / "verdad.pkl").read_bytes())
    arbol = v["arbol"]
    nodo = {x["id"]: x for x in arbol["nodos"]}
    tam = (5.0, 5.0 * (LIMITES[3] - LIMITES[2]) / (LIMITES[1] - LIMITES[0]))
    # el modelo del mundo
    fig, ax = plt.subplots(figsize=tam)
    img, ext = _fondo(v["grillas"][0])
    ax.imshow(img, origin="lower", extent=ext, interpolation="nearest")
    _zonas(ax, v)
    for c in v["conexiones"]:
        if nodo[f"p:{c['a']}"]["planta"] == 0:
            ax.plot(*c["centro"], "s", ms=4.5, mfc="white", mec=VERDE, mew=1.2)
    _nombres(ax, v, arbol, fontsize=10.5, weight="bold", color="0.1")
    _guardar(fig, ax, "t_plano.png")
    # la demo
    esc = json.loads((RES / "demo_orquestador" / "escenario.json").read_text(encoding="utf-8"))
    fig, ax = plt.subplots(figsize=tam)
    img, ext = _fondo(v["grillas"][0], color=False)
    ax.imshow(img, origin="lower", extent=ext, interpolation="nearest")
    _zonas(ax, v, fuerte="z3", alfa=0.45)
    _nombres(ax, v, arbol, fontsize=8.5, style="italic", color="0.35")
    p2, p3 = np.array(esc["rutas"]["P2"]), np.array(esc["rutas"]["P3"])
    ax.plot(p3[:, 0], p3[:, 1], color=NARANJA, lw=2.2)
    ax.plot(p2[:, 0], p2[:, 1], color=AZUL, lw=1.8, ls=(0, (4, 2)))
    pac, dea = esc["paciente_xy"], esc["dea"]["pos"]
    caja = dict(boxstyle="round,pad=0.22", fc="white", lw=0.8)
    ax.plot(*pac, marker="o", ms=10, color=ROJO, mec="white", mew=1.2, zorder=5)
    ax.text(pac[0] + 0.1, pac[1] - 1.05, "P1: paro", fontsize=11, weight="bold", color=ROJO, ha="center",
            bbox=dict(caja, ec=ROJO), zorder=6)
    for k, col, dx, dy, t in (("P2", AZUL, 0.0, 0.75, "P2 comprime"), ("P3", NARANJA, 0.3, -0.85, "P3 trae el DEA")):
        xy = esc["pos"][k]
        ax.plot(*xy, marker="o", ms=8, color=col, mec="white", mew=1.2, zorder=5)
        ax.text(xy[0] + dx, xy[1] + dy, t, fontsize=11, weight="bold", color=col, ha="center",
                bbox=dict(caja, ec=col), zorder=6)
    ax.plot(dea[0], dea[1], marker="s", ms=8, color="#16a34a", mec="white", mew=1.2, zorder=5)
    ax.text(dea[0] + 0.15, dea[1] + 0.75, "DEA", fontsize=11, weight="bold", color=VERDE, ha="center",
            bbox=dict(caja, ec=VERDE), zorder=6)
    _guardar(fig, ax, "t_demo.png")


def fig_revision():
    d = json.loads((RES / "evaluador" / "iter4.json").read_text(encoding="utf-8"))
    comparables = [t for t, x in d["revision"]["v3"]["por_tipo"].items()
                   if t in d["revision"]["v1"]["por_tipo"] and not t.startswith("accion_")]
    grupos = [("formato", ("tipos_malos",)), ("zona", ("zona_",)), ("acción", ("quedarse", "trasladar")), ("ruta", ("ruta_",)),
              ("destinatario", ("mensaje_a_",)), ("texto del\nmensaje", ("mensaje_que", "reserva_"))]
    vs = ("v1", "v2", "v3")
    tabla = {}
    for nombre, pref in grupos:
        for v in vs:
            pt = d["revision"][v]["por_tipo"]
            ts = [t for t in comparables if t.startswith(pref) and t in pt]
            n = sum(pt[t]["n"] for t in ts)
            tabla[nombre, v] = (100 * sum(pt[t]["bloqueadas"] for t in ts) / n if n else np.nan, n)
    faltan = [t for t in comparables if not any(t.startswith(p) for _, pr in grupos for p in pr)]
    assert not faltan, faltan
    fig, ax = plt.subplots(figsize=(3.45, 1.9))
    col = {"v1": "0.72", "v2": "#60a5fa", "v3": AZUL}
    rot = {"v1": "1. estructura (demo)", "v2": "2. + reglas de texto", "v3": "3. lista cerrada"}
    x = np.arange(len(grupos))
    for i, v in enumerate(vs):
        y = [tabla[g, v][0] for g, _ in grupos]
        ax.bar(x + (i - 1) * 0.27, y, 0.25, color=col[v], label=rot[v], zorder=3)
        for xi, yi in zip(x, y):
            if yi < 99.5:
                ax.text(xi + (i - 1) * 0.27, yi + 2, f"{yi:.0f}", ha="center", fontsize=6.3)
    ax.set_xticks(x, [g for g, _ in grupos], fontsize=7)
    ax.set_ylim(0, 118)
    ax.set_yticks([0, 50, 100])
    ax.set_ylabel("malas bloqueadas (%)", fontsize=7.5)
    ax.grid(axis="y", lw=0.4, color="0.85", zorder=0)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(ncol=3, fontsize=6.3, frameon=False, loc="upper center", bbox_to_anchor=(0.47, 1.2),
              columnspacing=0.9, handlelength=1.1, handletextpad=0.4)
    fig.tight_layout(pad=0.3)
    fig.savefig(FIG / "fig_revision.pdf")
    plt.close(fig)
    return {g.replace("\n", " "): {v: tabla[g, v] for v in vs} for g, _ in grupos}


def fig_vigencia():
    d = json.loads((RES / "evaluador" / "iter4.json").read_text(encoding="utf-8"))
    demo = json.loads((RES / "demo_orquestador" / "info.json").read_text(encoding="utf-8")) \
        if (RES / "demo_orquestador" / "info.json").exists() else {}
    t = sorted(int(k) for k in d["vigencia"])
    y = [d["vigencia"][str(k)]["vencidas_pct"] for k in t]
    p = d["protocolo"]
    fig, ax = plt.subplots(figsize=(3.45, 1.75))
    ax.plot([1] + t, [0] + y, color=ROJO, lw=1.6, marker="o", ms=3.2, zorder=4)
    ax.fill_between([1] + t, [0] + y, color=ROJO, alpha=0.10, zorder=1)
    ax.set_xscale("log")
    ax.set_xlim(1, 1000)
    ax.set_ylim(0, 100)
    marcas = [(p["llega_quien_comprime_s"]["mediana"], "primera\ncompresión", VERDE, 84),
              (p["llega_dea_s"]["mediana"], "llega\nel DEA", VERDE, 84),
              (148, "Qwen\nsin pensar", "0.25", 84), (327, "Qwen\npensando", "0.25", 84)]
    for xv, txt, c, yy in marcas:
        ax.axvline(xv, color=c, lw=0.9, ls=(0, (3, 2)), zorder=2)
        der = xv > 300
        ax.text(xv * (1.08 if der else 0.93), yy, txt, fontsize=6.2, color=c, ha="left" if der else "right",
                va="center", linespacing=0.95)
    ax.set_xticks([1, 5, 10, 20, 60, 120, 327], ["1", "5", "10", "20", "60", "120", "327"], fontsize=7)
    ax.minorticks_off()
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.tick_params(axis="y", labelsize=7)
    ax.set_xlabel("segundos desde la alerta", fontsize=7.5, labelpad=1)
    ax.set_ylabel("propuestas vencidas (%)", fontsize=7.5)
    ax.grid(axis="y", lw=0.4, color="0.88", zorder=0)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(pad=0.3)
    fig.savefig(FIG / "fig_vigencia.pdf")
    plt.close(fig)
    return demo


def main():
    FIG.mkdir(exist_ok=True)
    portada_vista()
    portada_planos()
    print(json.dumps(fig_revision(), ensure_ascii=False, indent=1))
    fig_vigencia()
    print("figuras en", FIG)


if __name__ == "__main__":
    main()
