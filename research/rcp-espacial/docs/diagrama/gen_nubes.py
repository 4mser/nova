"""Figuras y tabla del capitulo «El estado del mundo de la vuelta del 25-11»: las nubes de puntos y los grafos.

    python docs/diagrama/gen_nubes.py      # desde la raiz del repo; escribe docs/diagrama/gen/

No corre ninguna red: lee resultados/vivo_20261125_*/ (la salida del kernel de Kaggle de cada foto y el
estado_del_mundo.json que armo el PC esa tarde) y vuelve a armar el estado y el grafo con el estado_mundo.py de hoy.
La ronda se une con mapa_vivo.py y las mismas reglas de guiado.py (las fotos cuyo piso no calza quedan fuera).

Escribe en gen/:
- fig_nube_foto1.png        la foto 1: nube 3D con los colores de la foto, nube por categoria y planta del piso
- fig_vuelta_a.png, _b.png  las 7 fotos: foto, nube por categoria, planta y grafo
- fig_ronda.png             la nube y la planta unidas de la ronda
- grafo_foto1.tex           el grafo del estado del mundo de la foto 1 (TikZ, en negro)
- grafo_foto1_personas.tex  el mismo grafo con los gemelos del ejemplo del capitulo 4 y los roles del generador
- tab_mundo_vuelta.tex      cifras por foto (entra con \\filasgen)
- cifras_mundo.tex          macros con las cifras que cita el texto
"""
import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
GEN = Path(__file__).resolve().parent / "gen"
sys.path.insert(0, str(RAIZ))
import aviso as av  # noqa: E402
import caminos  # noqa: E402
import estado_mundo as em  # noqa: E402
import guiado  # noqa: E402
import mapa_vivo  # noqa: E402
import personas as pe  # noqa: E402

FOTOS = sorted(p.parent.name for p in (RAIZ / "resultados").glob("vivo_20261125_*/mapas.npz"))
FOTO1 = "vivo_20261125_111249_896"
NOMBRE_CAT = {v: k for k, v in em.CAT.items()}
# los mismos colores que fig_foto1.png (gen_cap3.py) y que mapa.png (estado_mundo.dibujar_mapa)
COLOR_CAT = {"sin": "#ffffff", "suelo": "#22c55e", "blando": "#f97316", "elevado": "#3b82f6", "peligro": "#ef4444",
             "persona": "#a855f7", "estructura": "#d4d4d4", "otro": "#eab308"}
COLOR_MAPA = {"desconocido": "#f1f5f9", "libre": "#86efac", "ocupado": "#475569", "peligro": "#f87171"}
TECHO_M = 2.2       # lo que esta mas arriba se saca de la vista oblicua, para ver adentro de la pieza
LEJOS_M = 7.0
PUNTOS_VISTA = 140_000
# el ejemplo del capitulo 4 (las mismas posiciones que gen_cap4.py)
POS = {"P1": ((0.4, 2.2, 0.12), "acostado", "paciente"),
       "A": ((1.1, 1.0, 0.0), "de pie", "ayudante"),
       "B": ((-0.6, 4.3, 0.0), "de pie", "ayudante")}
DEA = {"id": "dea", "pos": (0.0, 0.0, 0.9)}


def coma(x, nd=2):
    s = f"{x:.{nd}f}"
    if float(s) == 0:
        s = s.lstrip("-")
    return s.replace(".", ",")


def tex(s):
    rep = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
           "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(rep.get(c, c) for c in str(s))


def hora(nombre):
    h = nombre.split("_")[2]
    return f"{h[:2]}:{h[2:4]}:{h[4:6]}"


# ------------------------------------------------------------------ datos

def cargar(nombre):
    d = RAIZ / "resultados" / nombre
    m = dict(np.load(d / "mapas.npz", allow_pickle=False))
    info = json.loads((d / "info.json").read_text(encoding="utf-8"))
    e, ex = em.construir_estado(m, info)
    guardado = json.loads((d / "estado_del_mundo.json").read_text(encoding="utf-8"))
    # el piso y las zonas tienen que ser los de esa tarde; el grafo se vuelve a armar con las reglas de hoy
    # (piso fiable, apoyos sin ciclos) y se guarda el de esa tarde para comparar
    assert guardado["marco"]["altura_camara_m"] == e["marco"]["altura_camara_m"], nombre
    assert len(guardado["candidatos_rcp"]) == len(e["candidatos_rcp"]), nombre
    e["grafo"] = em.grafo_escena(e, np.array([[0.0, 0.0, e["marco"]["altura_camara_m"]]]))
    e["grafo_25_11"] = guardado["grafo"]
    return m, e, ex


def muestra(ex, n=PUNTOS_VISTA, semilla=0):
    """Indices (planos) de los puntos validos que entran en la vista: bajo el techo y a menos de LEJOS_M."""
    Q = ex["Q"].reshape(-1, 3)
    ok = np.isfinite(Q).all(1) & (Q[:, 2] < TECHO_M) & (np.hypot(Q[:, 0], Q[:, 1]) < LEJOS_M)
    idx = np.flatnonzero(ok)
    if len(idx) > n:
        idx = np.sort(np.random.default_rng(semilla).choice(idx, n, replace=False))
    return idx


def colores_cat(cat_plano):
    tabla = np.array([to_rgb(COLOR_CAT[NOMBRE_CAT[k]]) for k in range(len(NOMBRE_CAT))])
    return tabla[np.clip(cat_plano, 0, len(NOMBRE_CAT) - 1)]


# ------------------------------------------------------------------ dibujo

def proyectar(X, ojo, mira):
    """Camara virtual con perspectiva: (u, v) en el plano de la imagen y la profundidad."""
    ojo, mira = np.asarray(ojo, float), np.asarray(mira, float)
    zc = mira - ojo
    zc /= np.linalg.norm(zc)
    xc = np.cross(zc, [0.0, 0.0, 1.0])
    xc /= np.linalg.norm(xc)
    yc = np.cross(xc, zc)
    d = np.asarray(X, float) - ojo
    prof = d @ zc
    with np.errstate(divide="ignore", invalid="ignore"):
        return (d @ xc) / prof, (d @ yc) / prof, prof


def vista_oblicua(ax, X, col, ojo, mira, zonas=(), camaras=(), ejes=True, tam=0.5):
    u, v, prof = proyectar(X, ojo, mira)
    ok = prof > 0.2
    orden = np.flatnonzero(ok)[np.argsort(-prof[ok])]      # de lejos a cerca: lo cercano tapa
    ax.scatter(u[orden], v[orden], c=col[orden], s=tam, marker=".", linewidths=0, rasterized=True)
    for i, z in enumerate(zonas):
        es = np.array(z["esquinas"] + [z["esquinas"][0]], float)
        zu, zv, _ = proyectar(np.column_stack([es, np.full(len(es), 0.02)]), ojo, mira)
        ax.plot(zu, zv, color=em.COLOR_ZONA if i == 0 else "black", lw=1.4 if i == 0 else 0.7,
                ls="-" if i == 0 else "--")
    for c in camaras:
        cu, cv, _ = proyectar(np.array([c]), ojo, mira)
        pu, pv, _ = proyectar(np.array([[c[0], c[1], 0.0]]), ojo, mira)
        ax.plot([cu[0], pu[0]], [cv[0], pv[0]], color="black", lw=0.5, ls=":")
        ax.plot(cu, cv, marker="^", ms=4, color="black")
    if ejes:   # el marco del piso: x a la derecha, y hacia adelante, 1 m cada uno, desde el piso bajo la camara
        o = proyectar(np.array([[0.0, 0.0, 0.0]]), ojo, mira)
        for punta, letra in (([1.0, 0, 0], "x"), ([0, 1.0, 0], "y"), ([0, 0, 1.0], "z")):
            p = proyectar(np.array([punta]), ojo, mira)
            ax.annotate("", (p[0][0], p[1][0]), (o[0][0], o[1][0]),
                        arrowprops=dict(arrowstyle="-|>", lw=0.7, color="black", mutation_scale=6))
            ax.text(p[0][0], p[1][0], " " + letra, fontsize=6, va="center")
    ax.set_aspect("equal")
    ax.axis("off")


def ojo_por_defecto(X):
    """Desde atras, a la izquierda y arriba de la camara: se ve el piso, los muebles y la profundidad."""
    c = np.median(X[:, :2], 0)
    return (float(c[0]) - 2.4, float(c[1]) - 4.2, 4.4), (float(c[0]), float(c[1]), 0.3)


def imagen_grilla(libre, ocupado, peligro):
    img = np.ones(libre.shape + (3,)) * np.array(to_rgb(COLOR_MAPA["desconocido"]))
    img[libre] = to_rgb(COLOR_MAPA["libre"])
    img[ocupado] = to_rgb(COLOR_MAPA["ocupado"])
    img[peligro] = to_rgb(COLOR_MAPA["peligro"])
    return img


def planta(ax, e, ex, rotulos=True, fs=5):
    g = ex["grilla"]
    ax.imshow(imagen_grilla(ex["libre"], ex["ocupado"], ex["peligro"]), origin="lower", extent=g.extent(),
              interpolation="nearest")
    for i, z in enumerate(e["candidatos_rcp"]):
        es = np.array(z["esquinas"] + [z["esquinas"][0]])
        ax.plot(es[:, 0], es[:, 1], color=em.COLOR_ZONA if i == 0 else "black", lw=1.2 if i == 0 else 0.6,
                ls="-" if i == 0 else "--")
        ax.text(*z["centro"], f"RCP {i + 1}", ha="center", va="center", fontsize=fs, weight="bold")
    if rotulos:
        for o in e["superficies"] + e["objetos"]:
            if o["categoria"] != "suelo" and o["altura_min_m"] < 1.5:
                ax.text(o["centro"][0], o["centro"][1], o["nombre"], fontsize=fs - 0.5, ha="center", va="center",
                        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.75))
    ax.plot(0, 0, marker="^", ms=4, color="black")
    ax.set_aspect("equal")
    ax.tick_params(labelsize=fs, length=2, pad=1)


# ------------------------------------------------------------------ grafo

def disponer(grafo, sep=1.0, esc=0.9):
    """Posiciones (x, nivel) para dibujar el grafo por pisos: el piso abajo, lo que esta sobre el piso encima y lo
    que esta sobre eso mas arriba. Dentro de un nivel se respeta el orden izquierda-derecha del mundo (x)."""
    nodos = {n["id"]: n for n in grafo["nodos"]}
    sobre = {a["de"]: a["a"] for a in grafo["aristas"] if a["rel"] in ("sobre", "en") and a["a"] in nodos}
    nivel = {"piso": 0}

    def niv(k, vistos=()):
        if k in nivel:
            return nivel[k]
        if k in sobre and sobre[k] not in vistos:
            nivel[k] = niv(sobre[k], vistos + (k,)) + 1
        else:
            nivel[k] = 1
        return nivel[k]

    for k in nodos:
        if nodos[k]["categoria"] != "camara":
            niv(k)
    pos = {}
    for lv in sorted(set(nivel.values()) - {0}):
        ks = [k for k in nivel if nivel[k] == lv]
        base = {k: (pos[sobre[k]][0] if k in sobre and sobre[k] in pos else nodos[k]["pos"][0] * esc) for k in ks}
        ks.sort(key=lambda k: (base[k], nodos[k]["pos"][0]))
        xs = [base[k] for k in ks]
        for i in range(1, len(xs)):
            xs[i] = max(xs[i], xs[i - 1] + sep)
        corr = (np.mean([base[k] for k in ks]) - np.mean(xs))
        for k, x in zip(ks, xs):
            pos[k] = (x + corr, lv)
    xs = [p[0] for p in pos.values()] or [0.0]
    pos["piso"] = ((min(xs) + max(xs)) / 2, 0)
    return pos, nivel, (min(xs), max(xs))


def rotulo_nodo(n):
    x, y, z = n["pos"]
    return n["nombre"], f"{n['id']} · {coma(z, 2)} m"


def grafo_tikz(grafo, ruta, personas=None, sep_cm=2.6, alto_cm=1.9):
    """El grafo como tikzpicture (en negro, estilo de los diagramas del documento)."""
    pos, nivel, (x0, x1) = disponer(grafo, sep=1.0)
    nodos = {n["id"]: n for n in grafo["nodos"]}
    L = ["% generado por gen_nubes.py: no editar a mano",
         r"\begin{tikzpicture}[flujo, font=\footnotesize,",
         r"  obj/.style={draw, rectangle, align=center, inner sep=2pt, minimum height=7mm, text width=2.05cm},",
         r"  gem/.style={draw, rounded corners=3pt, dashed, align=center, inner sep=2pt, text width=3.1cm,",
         r"    fill=black!4},",
         r"  rel/.style={font=\scriptsize, fill=white, inner sep=0.8pt}]"]
    ancho_piso = (x1 - x0) * sep_cm + 2.4
    L.append(rf"\node[draw, rectangle, minimum width={ancho_piso:.2f}cm, minimum height=7mm, fill=black!8] (piso) "
             rf"at ({pos['piso'][0] * sep_cm:.2f},0) {{piso \quad {{\scriptsize z = 0 m, el marco de todo}}}};")
    for k, (x, lv) in pos.items():
        if k == "piso":
            continue
        nom, det = rotulo_nodo(nodos[k])
        L.append(rf"\node[obj] ({k}) at ({x * sep_cm:.2f},{lv * alto_cm:.2f}) "
                 rf"{{{tex(nom)}\\[-1pt]{{\scriptsize {tex(det)}}}}};")
    cam = [n for n in grafo["nodos"] if n["categoria"] == "camara"]
    arriba = max(nivel.values()) * alto_cm
    for n in cam:
        x, y, z = n["pos"]
        L.append(rf"\node[draw, rounded rectangle, align=center, inner sep=2.5pt] (camara) at "
                 rf"({(x1 * sep_cm) + 3.0:.2f},{arriba:.2f}) {{cámara\\[-1pt]{{\scriptsize ({coma(x, 1)}; "
                 rf"{coma(y, 1)}; {coma(z, 2)}) m}}}};")
    for a in grafo["aristas"]:
        if a["de"] not in pos and a["de"] != "camara" or a["a"] not in pos and a["a"] != "camara":
            continue
        if a["rel"] in ("sobre", "en"):
            L.append(rf"\draw[->] ({a['de']}) -- node[rel] {{{tex(a['rel'])}}} ({a['a']});")
        else:
            mismo = a["de"] in pos and a["a"] in pos and pos[a["de"]][1] == pos[a["a"]][1]
            # si el par ya tiene una flecha «sobre», la linea «junto a» se curva para que no se tapen
            doble = any(o["rel"] in ("sobre", "en") and {o["de"], o["a"]} == {a["de"], a["a"]}
                        for o in grafo["aristas"])
            curva = "bend left=28" if mismo else "bend left=40" if doble else ""
            etiqueta = f"{coma(a['dist'], 2)} m" if "dist" in a else tex(a["rel"])
            L.append(rf"\draw[dashed] ({a['de']}) to[{curva}] node[rel] {{{etiqueta}}} ({a['a']});")
    if personas:
        fila = arriba + 2.1
        orden = sorted(personas, key=lambda k: personas[k]["pos"][0])
        xs = np.linspace(x0 * sep_cm, x1 * sep_cm, len(orden)) if len(orden) > 1 else [0.0]
        for k, x in zip(orden, xs):
            p = personas[k]
            L.append(rf"\node[gem] (g{k}) at ({x:.2f},{fila:.2f}) {{{tex(p['titulo'])}\\[-1pt]"
                     rf"{{\scriptsize {tex(p['detalle'])}}}}};")
            if p.get("cerca"):
                L.append(rf"\draw[dashed, ->] (g{k}) to node[rel] {{{tex(p['cerca'][1])}}} ({p['cerca'][0]});")
    L.append(r"\end{tikzpicture}")
    ruta.write_text("\n".join(L) + "\n", encoding="utf-8")


def grafo_mpl(ax, grafo, fs=4.6):
    """El mismo grafo, chico, para la galeria de la vuelta. Si un nivel trae muchos nodos, se alternan arriba y
    abajo y la letra se achica, para que los nombres no se tapen."""
    pos, nivel, (x0, x1) = disponer(grafo, sep=1.0)
    nodos = {n["id"]: n for n in grafo["nodos"]}
    por_nivel = {}
    for k, (x, y) in pos.items():
        if k != "piso":
            por_nivel.setdefault(y, []).append(k)
    mas = max((len(v) for v in por_nivel.values()), default=1)
    fs = fs if mas <= 5 else max(3.2, fs * 5 / mas)
    for y, ks in por_nivel.items():
        if len(ks) > 5:
            for i, k in enumerate(sorted(ks, key=lambda k: pos[k][0])):
                pos[k] = (pos[k][0], y + (0.22 if i % 2 else -0.22))
    for a in grafo["aristas"]:
        if a["de"] in pos and a["a"] in pos:
            (xa, ya), (xb, yb) = pos[a["de"]], pos[a["a"]]
            if a["rel"] in ("sobre", "en"):
                ax.annotate("", (xb, yb + 0.18), (xa, ya - 0.18),
                            arrowprops=dict(arrowstyle="-|>", lw=0.5, color="black", mutation_scale=5))
            else:
                ax.plot([xa, xb], [ya + 0.05, yb + 0.05], color="black", lw=0.4, ls="--")
    for k, (x, y) in pos.items():
        texto = "piso" if k == "piso" else nodos[k]["nombre"][:11]
        ancho = (x1 - x0 + 1.2) if k == "piso" else None
        if ancho:
            ax.add_patch(plt.Rectangle((x - ancho / 2, y - 0.17), ancho, 0.34, fc="#e5e5e5", ec="black", lw=0.5))
            ax.text(x, y, texto, fontsize=fs, ha="center", va="center")
        else:
            ax.text(x, y, texto, fontsize=fs, ha="center", va="center",
                    bbox=dict(boxstyle="square,pad=0.25", fc="white", ec="black", lw=0.5))
    ax.set_xlim(x0 - 0.9, x1 + 0.9)
    ax.set_ylim(-0.5, max(nivel.values()) + 0.6)
    ax.axis("off")


PALETA = ["#1f77b4", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22", "#ff7f0e", "#393b79",
          "#ad494a", "#637939", "#7b4173"]


def colores_nodos(e):
    """Un color por nodo del grafo (los objetos que no son piso), el mismo en la foto y en el grafo."""
    en_grafo = {n["id"] for n in e["grafo"]["nodos"]}
    ids = sorted((o["id"] for o in e["superficies"] + e["objetos"] if o["categoria"] != "suelo" and o["id"] in en_grafo),
                 key=lambda k: int(k[1:]))
    return {k: PALETA[i % len(PALETA)] for i, k in enumerate(ids)}


def grafo_color(ax, grafo, color, fs=5.0):
    """El grafo con el id y el color de cada nodo, para leerlo junto a la foto marcada."""
    pos, nivel, (x0, x1) = disponer(grafo, sep=1.25)
    nodos = {n["id"]: n for n in grafo["nodos"]}
    por_nivel = {}
    for k, (x, y) in pos.items():
        if k != "piso":
            por_nivel.setdefault(y, []).append(k)
    for y, ks in por_nivel.items():
        if len(ks) > 4:
            for i, k in enumerate(sorted(ks, key=lambda k: pos[k][0])):
                pos[k] = (pos[k][0], y + (0.2 if i % 2 else -0.2))
    for a in grafo["aristas"]:
        if a["de"] not in pos or a["a"] not in pos:
            continue
        (xa, ya), (xb, yb) = pos[a["de"]], pos[a["a"]]
        if a["rel"] in ("sobre", "en"):
            ax.annotate("", (xb, yb + 0.17), (xa, ya - 0.17),
                        arrowprops=dict(arrowstyle="-|>", lw=0.6, color="black", mutation_scale=6))
        else:
            doble = any(o["rel"] in ("sobre", "en") and {o["de"], o["a"]} == {a["de"], a["a"]}
                        for o in grafo["aristas"])
            rad = 0.35 if ya == yb else 0.45 if doble else 0.0
            ax.annotate("", (xb, yb), (xa, ya), arrowprops=dict(arrowstyle="-", lw=0.5, ls="--", color="black",
                                                                connectionstyle=f"arc3,rad={rad}"))
            if "dist" in a:
                if doble:   # el arco se sale hacia un costado: el rótulo va ahí
                    xm, ym = (xa + xb) / 2 + 0.45 * (ya - yb) / 2, (ya + yb) / 2
                else:
                    xm, ym = (xa + xb) / 2, (ya + yb) / 2 + (0.32 * abs(xb - xa) / 2.5 if rad else 0)
                ax.text(xm, ym, f"{coma(a['dist'], 2)} m", fontsize=fs - 1, ha="center", va="center",
                        bbox=dict(boxstyle="square,pad=0.08", fc="white", ec="none"))
    for k, (x, y) in pos.items():
        if k == "piso":
            ancho = x1 - x0 + 1.6
            ax.add_patch(plt.Rectangle((x - ancho / 2, y - 0.17), ancho, 0.34, fc="#dcfce7", ec="black", lw=0.5))
            ax.text(x, y, "piso (z = 0)", fontsize=fs, ha="center", va="center")
            continue
        n = nodos[k]
        ax.text(x, y, f"{k} {n['nombre']}", fontsize=fs, ha="center", va="center",
                bbox=dict(boxstyle="square,pad=0.28", fc="white", ec=color.get(k, "black"), lw=1.1))
    ax.set_xlim(x0 - 1.0, x1 + 1.0)
    ax.set_ylim(-0.45, max(nivel.values()) + 0.5)
    ax.axis("off")


def lineas_nodos(e, color):
    """Qué es cada nodo y de dónde sale su lugar en el grafo, en una línea."""
    g = e["grafo"]
    sobre = {a["de"]: a["a"] for a in g["aristas"] if a["rel"] == "sobre"}
    nombre = {n["id"]: n["nombre"] for n in g["nodos"]}
    objs = {o["id"]: o for o in e["superficies"] + e["objetos"]}
    out = []
    for k in color:
        o = objs[k]
        x, y, z = o["centro"]
        dims = "×".join(coma(v, 1) for v in o["dims_m"])
        if not e["marco"].get("piso_fiable", True):
            apoyo = "apoyo desconocido (sin piso fiable)"
        elif k in sobre:
            apoyo = "sobre el piso" if sobre[k] == "piso" else f"sobre {sobre[k]} ({nombre.get(sobre[k], '')})"
        else:
            apoyo = f"sin apoyo: base a {coma(o['altura_min_m'], 2)} m y nada debajo"
        out.append((k, f"{k} {o['nombre']}: ({coma(x, 1)}; {coma(y, 1)}; {coma(z, 1)}) m · {dims} m · {apoyo}"))
    fuera = [o for o in objs.values() if o["categoria"] != "suelo" and o["id"] not in color]
    for o in fuera:
        out.append((None, f"{o['id']} {o['nombre']}: fuera del grafo (base a {coma(o['altura_min_m'], 2)} m: "
                          f"techo)"))
    pisos = [o for o in objs.values() if o["categoria"] == "suelo"]
    if len(pisos) > 1:
        out.append((None, "piso en " + str(len(pisos)) + " pedazos (" + ", ".join(o["id"] for o in pisos)
                    + "): el grafo usa un nodo"))
    return out


def fig_foto_grafo(m, e, ex, k, nombre, dudosa):
    """Una foto de la vuelta con cada objeto marcado con el mismo id y color que su nodo del grafo."""
    comp = ex["comp_id"]
    objs = e["superficies"] + e["objetos"]
    color = colores_nodos(e)
    H, W = comp.shape
    fig = plt.figure(figsize=(15.5 / 2.54, 9.6 / 2.54))
    gs = fig.add_gridspec(2, 2, width_ratios=[0.74, 1.26], height_ratios=[1.0, 0.7], wspace=0.03, hspace=0.04)
    a = fig.add_subplot(gs[:, 0])
    capa = np.zeros((H, W, 4))
    for o in objs:
        msk = comp == int(o["id"][1:])
        c, al = (("#22c55e", 0.22) if o["categoria"] == "suelo" else (color[o["id"]], 0.4) if o["id"] in color
                 else ("#9ca3af", 0.4))
        capa[msk] = (*to_rgb(c), al)
    a.imshow(m["rgb"])
    a.imshow(capa)
    puestos = []
    for o in objs:
        msk = comp == int(o["id"][1:])
        if not msk.any():
            continue
        c = color.get(o["id"], "#16a34a" if o["categoria"] == "suelo" else "#6b7280")
        a.contour(msk, levels=[0.5], colors=[c], linewidths=0.5)
        v, u = np.nonzero(msk)
        j = int(np.argmin((u - np.median(u)) ** 2 + (v - np.median(v)) ** 2))  # dentro del objeto aunque sea en C
        tu, tv = float(u[j]), float(v[j])
        paso = 0.035 * H if tv < 0.85 * H else -0.035 * H   # abajo de la foto se corre hacia arriba
        while any(abs(tu - pu) < 0.3 * W and abs(tv - pv) < 0.035 * H for pu, pv in puestos) and 0 < tv < H:
            tv += paso
        tv = float(np.clip(tv, 0.02 * H, 0.98 * H))
        puestos.append((tu, tv))
        if abs(tv - v[j]) > 0.02 * H:   # el rótulo se corrió: una línea lo une con su objeto
            a.plot([u[j], tu], [v[j], tv], color=c, lw=0.5)
            a.plot(u[j], v[j], "o", ms=1.6, color=c)
        a.text(tu, tv, f"{o['id']} {o['nombre']}", fontsize=4.4, ha="center", va="center",
               bbox=dict(boxstyle="square,pad=0.12", fc="white", ec=c, lw=0.6, alpha=0.92))
    a.axis("off")
    estado = ("en el mapa de la ronda" if not dudosa else "fuera del mapa: no encontró el piso"
              if "no se encontro" in dudosa else "fuera del mapa: tomó otro plano como piso")
    a.set_title(f"(a) foto {k} · {hora(nombre)} · {estado}", fontsize=5.6)
    b = fig.add_subplot(gs[0, 1])
    grafo_color(b, e["grafo"], color)
    if dudosa:
        b.text(0.5, 0.42, "sin piso fiable: no se dice qué está sobre qué", transform=b.transAxes,
               fontsize=5.4, ha="center", va="center", color="#b91c1c",
               bbox=dict(boxstyle="square,pad=0.2", fc="white", ec="#b91c1c", lw=0.6))
    b.set_title(f"(b) su grafo: {len(e['grafo']['nodos'])} nodos y {len(e['grafo']['aristas'])} aristas", fontsize=5.6)
    c = fig.add_subplot(gs[1, 1])
    c.axis("off")
    filas = lineas_nodos(e, color)
    paso = min(0.105, 0.98 / max(1, len(filas)))
    for i, (kk, t) in enumerate(filas):
        y = 0.98 - i * paso
        c.add_patch(plt.Rectangle((0.0, y - 0.03), 0.018, 0.06, transform=c.transAxes,
                                  fc=color.get(kk, "#9ca3af"), ec="none"))
        c.text(0.03, y, t, fontsize=4.6, va="center", transform=c.transAxes)
    if e["marco"].get("piso_fiable", True):
        c.set_title(f"(c) los nodos · cámara a {coma(e['marco']['altura_camara_m'], 2)} m del piso "
                    f"({e['marco']['metodo_piso']})", fontsize=5.6)
    else:
        c.set_title(f"(c) los nodos · cámara a {coma(e['marco']['altura_camara_m'], 2)} m de un plano que no es el piso",
                    fontsize=5.6)
    fig.savefig(GEN / f"fig_grafo_foto{k}.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


# ------------------------------------------------------------------ figuras

def fig_foto1(m, e, ex):
    idx = muestra(ex)
    X = ex["Q"].reshape(-1, 3)[idx]
    rgb = m["rgb"].reshape(-1, 3)[idx] / 255.0
    cat = colores_cat(ex["cat"].reshape(-1)[idx])
    ojo, mira = ojo_por_defecto(X)
    cam = [(0.0, 0.0, e["marco"]["altura_camara_m"])]
    fig = plt.figure(figsize=(15.5 / 2.54, 12.6 / 2.54))
    gs = fig.add_gridspec(2, 2, width_ratios=[1, 1.25], wspace=0.04, hspace=0.1)
    a = fig.add_subplot(gs[0, 0])
    a.imshow(m["rgb"])
    a.axis("off")
    a.set_title("(a) la foto que entra a Kaggle", fontsize=6.5)
    b = fig.add_subplot(gs[0, 1])
    vista_oblicua(b, X, rgb, ojo, mira, e["candidatos_rcp"], cam)
    b.set_title("(b) la nube de MoGe-2, con los colores de la foto", fontsize=6.5)
    c = fig.add_subplot(gs[1, 0])
    vista_oblicua(c, X, cat, ojo, mira, e["candidatos_rcp"], cam, ejes=False)
    c.set_title("(c) la misma nube por categoría (Mask2Former)", fontsize=6.5)
    d = fig.add_subplot(gs[1, 1])
    planta(d, e, ex, fs=5.5)
    d.set_title("(d) la grilla del piso desde arriba (celdas de 5 cm)", fontsize=6.5)
    leyenda = [Patch(fc=COLOR_CAT[k], ec="none", label=k) for k in ("suelo", "blando", "elevado", "peligro",
                                                                     "persona", "estructura", "otro")]
    leyenda += [Patch(fc=COLOR_MAPA[k], ec="black" if k == "desconocido" else "none", lw=0.3, label=f"grilla: {k}")
                for k in ("libre", "ocupado", "desconocido")]
    fig.legend(handles=leyenda, loc="lower center", ncol=5, fontsize=6, frameon=False, bbox_to_anchor=(0.5, -0.04))
    fig.savefig(GEN / "fig_nube_foto1.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def fig_vuelta(datos, dudosas, parte, nombres):
    fig = plt.figure(figsize=(15.5 / 2.54, 5.4 * len(nombres) / 2.54))
    gs = fig.add_gridspec(len(nombres), 4, width_ratios=[0.62, 1.25, 0.95, 1.35], wspace=0.06, hspace=0.18)
    for fila, nombre in enumerate(nombres):
        m, e, ex = datos[nombre]
        k = FOTOS.index(nombre) + 1
        idx = muestra(ex, n=90_000)
        X = ex["Q"].reshape(-1, 3)[idx]
        ojo, mira = ojo_por_defecto(X)
        a = fig.add_subplot(gs[fila, 0])
        a.imshow(m["rgb"])
        a.axis("off")
        nota = "fuera del mapa" if nombre in dudosas else "en el mapa"
        a.set_title(f"foto {k} · {hora(nombre)}\n{nota}", fontsize=6)
        b = fig.add_subplot(gs[fila, 1])
        vista_oblicua(b, X, colores_cat(ex["cat"].reshape(-1)[idx]), ojo, mira, e["candidatos_rcp"],
                      [(0.0, 0.0, e["marco"]["altura_camara_m"])], ejes=False, tam=0.35)
        b.set_title(f"nube · cámara a {coma(e['marco']['altura_camara_m'], 2)} m", fontsize=6)
        c = fig.add_subplot(gs[fila, 2])
        planta(c, e, ex, rotulos=False, fs=4.5)
        c.set_title(f"planta · {coma(e['piso']['libre_visible_m2'], 1)} m² libres · "
                    f"{len(e['candidatos_rcp'])} zona{'s' if len(e['candidatos_rcp']) != 1 else ''}", fontsize=6)
        d = fig.add_subplot(gs[fila, 3])
        grafo_mpl(d, e["grafo"])
        d.set_title(f"grafo · {len(e['grafo']['nodos'])} nodos, {len(e['grafo']['aristas'])} aristas", fontsize=6)
    fig.savefig(GEN / f"fig_vuelta_{parte}.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def ronda():
    """La ronda unida como en guiado.py: grilla y nube de cada foto, giradas por su rumbo; las dudosas fuera."""
    tomas = []
    for nombre in FOTOS:
        d = RAIZ / "resultados" / nombre
        lado = json.loads((RAIZ / "fotos" / f"{nombre}.json").read_text(encoding="utf-8"))
        tomas.append(dict(nombre=nombre, rumbo=lado["rumbo"], grilla=guiado.grilla_de(d), nube=guiado.nube_de(d)))
    dudosas = guiado.pisos_dudosos(tomas)
    en_mapa = [dict(rumbo=t["rumbo"], grilla=None if t["nombre"] in dudosas else t["grilla"],
                    nube=None if t["nombre"] in dudosas else t["nube"]) for t in tomas]
    mapa = mapa_vivo.fusionar([dict(rumbo=t["rumbo"], grilla=t["grilla"]) for t in en_mapa])
    nube = mapa_vivo.unir_nubes([dict(rumbo=t["rumbo"], nube=t["nube"]) for t in en_mapa])
    return tomas, dudosas, mapa, nube


def fig_ronda(mapa, nube):
    import base64
    n = nube["n"]
    xyz = np.frombuffer(nube["bytes"], np.float32, n * 3).reshape(n, 3).astype(float)
    rgb = np.frombuffer(nube["bytes"], np.uint8, n * 3, offset=n * 12).reshape(n, 3) / 255.0
    ok = np.isfinite(xyz).all(1) & (xyz[:, 2] < TECHO_M)
    xyz, rgb = xyz[ok], rgb[ok]
    cod = np.frombuffer(base64.b64decode(mapa["codigos"]), np.uint8).reshape(mapa["ny"], mapa["nx"])
    camaras = [(c["x"], c["y"], 1.6) for c in mapa["camaras"] if c["procesada"]]
    fig = plt.figure(figsize=(15.5 / 2.54, 7.6 / 2.54))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.3, 1], wspace=0.06)
    a = fig.add_subplot(gs[0, 0])
    c = np.median(xyz[:, :2], 0)
    vista_oblicua(a, xyz, rgb, (float(c[0]), float(c[1]) - 3.2, 5.2), (float(c[0]), float(c[1]), 0.0),
                  mapa["zonas"], camaras, tam=0.3)
    a.set_title(f"(a) la nube unida: {len(camaras)} fotos, {n:,} puntos".replace(",", "."), fontsize=7)
    b = fig.add_subplot(gs[0, 1])
    img = imagen_grilla(cod == mapa_vivo.LIBRE, cod == mapa_vivo.OCUPADO, cod == mapa_vivo.PELIGRO)
    x0, y0 = mapa["x0"], mapa["y0"]
    b.imshow(img, origin="lower", interpolation="nearest",
             extent=(x0, x0 + mapa["nx"] * mapa["celda"], y0, y0 + mapa["ny"] * mapa["celda"]))
    for i, z in enumerate(mapa["zonas"]):
        es = np.array(z["esquinas"] + [z["esquinas"][0]])
        b.plot(es[:, 0], es[:, 1], color=em.COLOR_ZONA if i == 0 else "black", lw=1.2 if i == 0 else 0.6)
        b.text(*z["centro"], f"RCP {i + 1}", ha="center", va="center", fontsize=5.5, weight="bold")
    for cm in mapa["camaras"]:
        b.plot(cm["x"], cm["y"], marker="^", ms=3.5, color="black" if cm["procesada"] else "#a3a3a3")
    b.set_aspect("equal")
    b.tick_params(labelsize=5.5, length=2, pad=1)
    b.set_title(f"(b) la planta unida: {coma(mapa['libre_m2'], 1)} m² libres, "
                f"{len(mapa['zonas'])} zona{'s' if len(mapa['zonas']) != 1 else ''}", fontsize=7)
    fig.savefig(GEN / "fig_ronda.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def personas_foto1(e, ex):
    """Los gemelos del ejemplo del capitulo 4 sobre el grafo de la foto 1, con los roles que da el generador."""
    ahora = 100.0
    gem = {}
    for k, (p, postura, rol) in POS.items():
        g = pe.Gemelo(k)
        g.rol, g.pos, g.t_pos, g.pos_fuente, g.postura = rol, p, ahora, "cámara (simulado)", postura
        gem[k] = g
    gem["P1"].estado = "sospecha_paro"
    conocido = ex["libre"] | ex["ocupado"]

    def camino(a, b):
        return caminos.distancia_por_piso(ex["grilla"], ex["ocupado"], ex["peligro"], a, b, conocido=conocido)[0]

    plan = av.planificar(e, gem, "P1", ahora=ahora, dea=DEA, camino=camino)
    papel = {v: r for r, v in plan["roles"].items()}
    objs = [n for n in e["grafo"]["nodos"] if n["categoria"] not in ("suelo", "camara", "zona")]
    out = {}
    for k, (p, postura, rol) in POS.items():
        o = min(objs, key=lambda n: math.hypot(n["pos"][0] - p[0], n["pos"][1] - p[1]))
        dist = math.hypot(o["pos"][0] - p[0], o["pos"][1] - p[1])
        if rol == "paciente":
            titulo, detalle = f"{k} · paciente", "pérdida de pulso"
        else:
            hace = {"comprime": "comprime", "trae_dea": "trae el DEA", "releva": "releva"}.get(papel.get(k), "sin rol")
            titulo, detalle = f"{k} · {hace}", postura
        out[k] = dict(pos=p, titulo=titulo, detalle=f"{detalle}, ({coma(p[0], 1)}; {coma(p[1], 1)}) m",
                      cerca=(o["id"], f"a {coma(dist, 1)} m"))
    return out, plan


def main():
    GEN.mkdir(exist_ok=True)
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Latin Modern Roman", "CMU Serif", "DejaVu Serif"],
                         "font.size": 7})
    tomas, dudosas, mapa, nube = ronda()
    datos = {n: cargar(n) for n in FOTOS}
    fig_foto1(*datos[FOTO1])
    fig_vuelta(datos, dudosas, "a", FOTOS[:4])
    fig_vuelta(datos, dudosas, "b", FOTOS[4:])
    fig_ronda(mapa, nube)
    for k, nombre in enumerate(FOTOS, 1):
        fig_foto_grafo(*datos[nombre], k, nombre, dudosas.get(nombre))
    e1, ex1 = datos[FOTO1][1], datos[FOTO1][2]
    grafo_tikz(e1["grafo"], GEN / "grafo_foto1.tex")
    gem, plan = personas_foto1(e1, ex1)
    grafo_tikz(e1["grafo"], GEN / "grafo_foto1_personas.tex", personas=gem)

    filas = []
    for k, nombre in enumerate(FOTOS, 1):
        m, e, ex = datos[nombre]
        g = e["grafo"]
        n_obj = len([o for o in e["superficies"] + e["objetos"] if o["categoria"] != "suelo"])
        en = "fuera" if nombre in dudosas else "sí"
        filas.append(" & ".join([str(k), hora(nombre), coma(e["marco"]["altura_camara_m"], 2),
                                 tex(e["marco"]["metodo_piso"]) + ("" if e["marco"]["piso_fiable"] else r"$^\dagger$"),
                                 coma(e["piso"]["libre_visible_m2"], 1),
                                 str(n_obj), f"{len(g['nodos'])}/{len(g['aristas'])}", str(len(e["candidatos_rcp"])),
                                 en]) + r" \\")
    (GEN / "tab_mundo_vuelta.tex").write_text("% generado por gen_nubes.py: no editar a mano\n" + "\n".join(filas)
                                              + "\n", encoding="utf-8")
    g1 = e1["grafo"]
    cifras = {
        "MundoFotos": len(FOTOS), "MundoEnMapa": len(FOTOS) - len(dudosas), "MundoFuera": len(dudosas),
        "MundoPuntosRonda": f"{nube['n']:,}".replace(",", "."), "MundoLibreRonda": coma(mapa["libre_m2"], 1),
        "MundoZonasRonda": len(mapa["zonas"]), "MundoNodosUno": len(g1["nodos"]), "MundoAristasUno": len(g1["aristas"]),
        "MundoPuntosVista": f"{PUNTOS_VISTA:,}".replace(",", "."), "MundoTecho": coma(TECHO_M, 1),
        "MundoMetaEjemplo": plan["meta"],
        "MundoRefPaciente": tex(av.referencia(e1, POS["P1"][0])),
        "MundoLlegaComp": coma(plan["tiempos_s"]["llega_quien_comprime"], 1),
        "MundoLlegaDea": coma(plan["tiempos_s"]["llega_dea"], 1),
        "MundoValidos": "sí" if all(bool(np.asarray(d[0]["valido"]).all()) for d in datos.values()) else "no",
    }
    with open(GEN / "cifras_mundo.tex", "w", encoding="utf-8") as f:
        f.write("% generado por gen_nubes.py: no editar a mano\n")
        for k, v in cifras.items():
            f.write(rf"\newcommand*\{k}{{{v}}}" + "\n")
    print("fuera del mapa:", {k: v for k, v in dudosas.items()})
    print("cifras:", cifras)
    print("listo:", ", ".join(sorted(p.name for p in GEN.glob("*") if "mundo" in p.name or "nube" in p.name
                                     or "vuelta_" in p.name or "ronda" in p.name or "grafo" in p.name)))


if __name__ == "__main__":
    main()
