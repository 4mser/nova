"""Cifras y figuras de las pruebas con datos reales, para el informe corto (informe.tex) y el paper.

    python docs/diagrama/gen_reales.py      # desde la raíz del repo; escribe docs/diagrama/gen/

No corre redes: lee lo que ya dejaron los kernels de Kaggle y el núcleo en resultados/ y trabajo/.
- cifras_reales.tex: macros con cada número medido (Hypersim, HM3D, redes contra la verdad, banco, Qwen, demo).
- fig_hs_planta.png, fig_hm3d_plano.png: los planos que ya dibujó el núcleo.
- fig_redes_filas.png: foto | verdad | Mask2Former | error de profundidad de MoGe-2, en tres renders elegidos.
- fig_categorias.pdf: acierto de Mask2Former por categoría.
- fig_demo_plano.png: el escenario de la demo del orquestador sobre la planta 0.
- fig_qwen_tiempos.pdf: segundos por pregunta de la prueba corta de Qwen.
Los renders de HM3D tienen licencia académica: las figuras quedan en gen/ (fuera de git).
"""
import json
import pickle
import shutil
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = Path(__file__).resolve().parent / "gen"
RES = RAIZ / "resultados"
sys.path.insert(0, str(RAIZ))

GRIS = {"piso": "0.25", "linea": "0.15"}
NOMBRE_TIPO = {"ruta": "ruta", "contar": "contar", "pieza_de_objeto": "pieza de objeto", "zona_rcp": "zona RCP",
               "planta": "planta", "junto_a": "junto a"}


def coma(x, d=1):
    return f"{x:.{d}f}".replace(".", "{,}")


def miles(n):
    s = f"{int(n):,}".replace(",", "\\,")
    return s


def tex(s):
    """Texto libre del modelo dentro de una macro de LaTeX."""
    for x, y in (("\\", r"\textbackslash{}"), ("~", r"\textasciitilde{}"), ("%", r"\%"), ("&", r"\&"),
                 ("#", r"\#"), ("_", r"\_"), ("$", r"\$")):
        s = s.replace(x, y)
    return s


def pct(x, d=1):
    return coma(100 * x, d)


class Macros:
    def __init__(self):
        self.lineas = ["% generado por gen_reales.py: no editar a mano"]

    def __setitem__(self, k, v):
        self.lineas.append(f"\\newcommand*\\{k}{{{v}}}")

    def escribir(self, ruta):
        ruta.write_text("\n".join(self.lineas) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ Hypersim

def hypersim(M):
    from depto import piezas
    d = RES / "depto_hs_050_003"
    g = json.loads((d / "grafo_depto.json").read_text(encoding="utf-8"))
    r = g["resumen"]
    M["HsFotos"] = r["fotos"]
    M["HsConGrilla"] = r["fotos_con_grilla"]
    M["HsSinPiso"] = r["fotos_sin_piso"]
    M["HsObs"] = miles(r["objetos"]["observaciones"])
    M["HsObjetos"] = r["objetos"]["globales"]
    M["HsConfirmados"] = r["objetos"]["confirmados"]
    M["HsLibre"] = coma(r["grilla"]["libre_m2"])
    M["HsZonas"] = r["zonas"]
    M["HsRegiones"] = r["regiones"]
    M["HsCierre"] = coma(g["reglas"]["piezas"]["cierre_puerta_m"], 2)
    z = np.load(d / "grafo_grillas.npz")
    for nombre, radio in (("HsAreaUna", 0.45), ("HsAreasTres", 0.55)):
        lab, n = piezas.regiones(z["estado"], z["pared"], 0.05, radio=radio)
        areas = sorted((float((lab == k).sum()) * 0.0025 for k in range(1, n + 1)), reverse=True)
        M[nombre] = "; ".join(coma(a) for a in areas)
        M[nombre + "N"] = n
    shutil.copy(d / "planta.png", SALIDA / "fig_hs_planta.png")


# ------------------------------------------------------------------ HM3D: árbol del mundo

def arbol_hm3d(M):
    a = json.loads((RES / "hm3d_00861" / "arbol_mundo.json").read_text(encoding="utf-8"))
    r = a["resumen"]
    for k, n in (("HmPlantas", "plantas"), ("HmPiezas", "piezas"), ("HmAreas", "areas"), ("HmObjetos", "objetos"),
                 ("HmZonas", "zonas_rcp")):
        M[k] = r[n]
    rel = Counter(e["rel"] for e in a["aristas"])
    M["HmConexiones"] = rel["conecta_con"]
    M["HmJunto"] = rel["junto a"]
    zj = [n for n in a["nodos"] if n["tipo"] == "zona_rcp" and n.get("espacio_justo")]
    M["HmZonasJustas"] = len(zj)
    shutil.copy(RES / "hm3d_00861" / "plano_arbol.png", SALIDA / "fig_hm3d_plano.png")
    return a


# ------------------------------------------------------------------ redes contra la verdad

def redes(M):
    c = json.loads((RES / "hm3d_00861_redes" / "comparacion.json").read_text(encoding="utf-8"))
    p = c["profundidad"]
    M["RdFotos"] = c["fotos"]
    M["RdObjetos"] = miles(c["objetos"])
    M["RdPisoIoU"] = pct(c["piso_iou"])
    M["RdProfRel"] = pct(p["rel_mediana"])
    M["RdProfRelEsc"] = pct(p["rel_mediana_escalada"])
    M["RdEscala"] = coma(p["escala_mediana"], 3)
    M["RdEscalaPnoventa"] = pct(p["error_escala_p90"], 0)
    claves = {"piso": "Piso", "blando": "Blando", "firme elevado": "Firme", "peligro": "Peligro",
              "estructura": "Estructura", "otro": "Otro"}
    for cat, k in claves.items():
        x = c["por_categoria"][cat]
        M[f"RdAcierto{k}"] = pct(x["acierto"], 0)
        M[f"RdN{k}"] = x["objetos"]
    conf = c["confusion"]
    M["RdPeligroEstructura"] = conf.get("peligro -> estructura", 0)
    M["RdPeligroOtro"] = conf.get("peligro -> otro", 0)
    M["RdFirmeEstructura"] = conf.get("firme elevado -> estructura", 0)
    M["RdOtroFirme"] = conf.get("otro -> firme elevado", 0)
    peligros_por_clase(M)
    figura_categorias(c)
    figura_filas()


def peligros_por_clase(M):
    """Qué clase de ADE20K pone Mask2Former en la mayoría de los píxeles de cada peligro de la verdad (mismo filtro
    de ≥ MIN_PX píxeles que comparar_redes). Separa el error de la red del de la regla de categorías."""
    from PIL import Image
    from publico import comparar_redes as cr
    from publico import hm3d
    redes_d = RES / "hm3d_00861_redes"
    fotos = RAIZ / "trabajo" / "hm3d" / "00861_fotos"
    carpeta = next((RAIZ / "trabajo" / "hm3d" / "escena").glob("00861-*"))
    clase = {k: v["clase"] for k, v in hm3d.leer_semantica(carpeta).items()}
    peligro = {k for k, x in clase.items() if hm3d.categoria(x) == 4}
    nombres = json.loads((redes_d / "nombres_clases.json").read_text(encoding="utf-8"))
    vistas = json.loads((redes_d / "vistas.json").read_text(encoding="utf-8"))
    votos = Counter()
    for k, foto in enumerate(vistas):
        inst = np.asarray(Image.open(fotos / foto / "instancia.png")).astype(np.int64)
        ids, n = np.unique(inst, return_counts=True)
        et = None
        for oid, px in zip(ids, n):
            if int(oid) in peligro and px >= cr.MIN_PX:
                if et is None:
                    et = np.load(redes_d / f"vista_{k:03d}.npz")["etiquetas"].astype(np.int64)
                a = Counter(et[inst == oid].tolist()).most_common(1)[0][0]
                votos[nombres.get(str(a), "?").split(",")[0].strip()] += 1
    escalera = sum(v for k, v in votos.items() if "stair" in k or k == "step")
    baranda = votos["railing"] + votos["bannister"]
    M["RdPeligroTotal"] = sum(votos.values())
    M["RdPeligroEscalera"] = escalera
    M["RdPeligroBaranda"] = baranda
    M["RdPeligroOtraCosa"] = sum(votos.values()) - escalera - baranda
    M["RdPeligroConRegla"] = pct((escalera + baranda) / sum(votos.values()), 0)


def figura_categorias(c):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    orden = ["piso", "estructura", "blando", "firme elevado", "otro", "peligro"]
    acierto = [100 * c["por_categoria"][k]["acierto"] for k in orden]
    n = [c["por_categoria"][k]["objetos"] for k in orden]
    plt.rcParams.update({"font.size": 9, "font.family": "serif"})
    fig, ax = plt.subplots(figsize=(5.6, 2.3))
    y = np.arange(len(orden))[::-1]
    ax.barh(y, acierto, color=["0.55" if k != "peligro" else "0.15" for k in orden], height=0.62)
    for yi, a, ni in zip(y, acierto, n):
        ax.text(a + 1.2, yi, f"{a:.0f} %  ({ni} objetos)".replace(".", ","), va="center", fontsize=8)
    ax.set_yticks(y, orden)
    ax.set_xlim(0, 118)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("objetos de la verdad cuya categoría acierta Mask2Former (%)")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(SALIDA / "fig_categorias.pdf")
    plt.close(fig)


def figura_filas():
    """Tres renders: uno bueno, la escalera que Mask2Former no ve como peligro y uno pegado a un muro."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    from publico import comparar_redes as cr
    from publico import hm3d
    redes_d = RES / "hm3d_00861_redes"
    fotos = RAIZ / "trabajo" / "hm3d" / "00861_fotos"
    carpeta = next((RAIZ / "trabajo" / "hm3d" / "escena").glob("00861-*"))
    clase = {k: v["clase"] for k, v in hm3d.leer_semantica(carpeta).items()}
    cat_gt = {k: hm3d.categoria(x) for k, x in clase.items()}
    cat_pred = cr._cat_ade(json.loads((redes_d / "nombres_clases.json").read_text(encoding="utf-8")))
    lut_pred = np.full(max(cat_pred) + 2, 7, np.int64)
    for k, v in cat_pred.items():
        lut_pred[k] = v
    vistas = json.loads((redes_d / "vistas.json").read_text(encoding="utf-8"))
    elegidas = [("hm_00861_p0_005_090", "(a) pasillo"),
                ("hm_00861_p1_022_000", "(b) escalera"),
                ("hm_00861_p0_008_270", "(c) ventana, sin piso")]
    plt.rcParams.update({"font.size": 8, "font.family": "serif"})
    fig, axs = plt.subplots(3, 4, figsize=(7.2, 5.6))
    for fila, (nombre, titulo) in enumerate(elegidas):
        k = vistas.index(nombre)
        z = np.load(redes_d / f"vista_{k:03d}.npz")
        d = fotos / nombre
        gt = np.load(d / "profundidad.npy").astype(np.float64)
        inst = np.asarray(Image.open(d / "instancia.png")).astype(np.int64)
        lut_gt = np.zeros(max(int(inst.max()), max(cat_gt)) + 1, np.int64)
        for oid, cc in cat_gt.items():
            lut_gt[oid] = cc
        g_cat = lut_gt[inst]
        et = z["etiquetas"].astype(np.int64)
        p_cat = np.where(et >= 0, lut_pred[np.clip(et, 0, None)], 0)
        rgb = np.asarray(Image.open(d / "foto.jpg").convert("RGB"))
        zp = z["z"].astype(np.float64)
        r = cr.profundidad(zp, z["valido"], gt)
        err = np.where(z["valido"] & (gt > 0), np.abs(zp - gt) / np.maximum(gt, 1e-6), np.nan)
        paneles = [rgb, cr._pintar(g_cat, rgb), cr._pintar(p_cat, rgb), err]
        for j, im in enumerate(paneles):
            ax = axs[fila, j]
            if j == 3:
                ax.imshow(np.clip(im, 0, 0.5), cmap="gray_r", vmin=0, vmax=0.5)
                ax.text(4, 14, f"mediana {100 * r['rel_mediana']:.1f} %".replace(".", ","), fontsize=7,
                        color="black", bbox=dict(fc="white", ec="none", pad=1.2))
            else:
                ax.imshow(im)
            ax.set_xticks([])
            ax.set_yticks([])
            if j == 0:
                ax.set_ylabel(titulo, fontsize=8)
    for j, t in enumerate(["foto (render de HM3D)", "verdad", "Mask2Former", "error de MoGe-2"]):
        axs[0, j].set_title(t, fontsize=8)
    from matplotlib.patches import Patch
    nombres = {1: "piso", 2: "blando", 3: "firme elevado", 4: "peligro", 6: "estructura", 7: "otro",
               0: "sin etiqueta"}
    fig.legend(handles=[Patch(color=np.array(cr.COLOR_CAT[k]) / 255, label=nombres[k]) for k in nombres],
               loc="lower center", ncol=7, fontsize=7, frameon=False)
    fig.text(0.99, 0.045, "error: blanco 0 %, negro ≥ 50 %", ha="right", fontsize=7)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(SALIDA / "fig_redes_filas.png", dpi=220)
    plt.close(fig)


# ------------------------------------------------------------------ banco y Qwen

def banco_y_qwen(M):
    d = RES / "banco_grafo" / "hm3d_00861"
    banco = [json.loads(x) for x in (d / "banco.jsonl").read_text(encoding="utf-8").splitlines() if x]
    memoria = (d / "memoria.txt").read_text(encoding="utf-8")
    M["BcPreguntas"] = len(banco)
    M["BcMemoria"] = miles(len(memoria))
    from orquestador import banco_grafo as bg
    n, triv = Counter(), Counter()
    for p in banco:
        n[p["tipo"]] += 1
        if "trivial" in p:
            triv[p["tipo"]] += bg.verificar(p, p["trivial"])["ok"]
    filas = []
    for tipo in ("ruta", "contar", "pieza_de_objeto", "zona_rcp", "planta", "junto_a"):
        filas.append(f"{NOMBRE_TIPO[tipo]} & {n[tipo]} & {triv[tipo]} & {pct(triv[tipo] / n[tipo], 0)}~\\% \\\\")
    (SALIDA / "tab_banco.tex").write_text("\n".join(filas) + "\n", encoding="utf-8")
    M["BcTrivialTotal"] = sum(triv.values())
    M["BcTrivialPct"] = pct(sum(triv.values()) / len(banco), 0)
    M["BcZonaTrivial"] = f"{triv['zona_rcp']}/{n['zona_rcp']}"

    q = RES / "qwen_linea_base"
    ev = json.loads((q / "evaluacion.json").read_text(encoding="utf-8"))
    info = json.loads((q / "info.json").read_text(encoding="utf-8"))
    rs = [json.loads(x) for x in (q / "respuestas.jsonl").read_text(encoding="utf-8").splitlines() if x]
    tipo_de = {p["id"]: p["tipo"] for p in banco}
    M["QwN"] = info["n_preguntas"]
    for modo, k in (("sin_pensar", "Sin"), ("pensar", "Pen")):
        s = ev[modo]
        M[f"Qw{k}Ok"] = s["total"]["ok"]
        M[f"Qw{k}Seg"] = coma(s["segundos_mediana"])
        M[f"Qw{k}Tok"] = f"{s['tokens_salida_mediana']:.0f}"
        M[f"Qw{k}Cortadas"] = s["cortadas"]
        r = [x for x in rs if x["modo"] == modo]
        M[f"Qw{k}SegMax"] = coma(max(x["segundos"] for x in r))
        M[f"Qw{k}TokMax"] = miles(max(x["tokens_salida"] for x in r))
    M["QwTokS"] = coma(statistics.median(x["tok_s"] for x in rs if x.get("tok_s")))
    M["QwPromptFrio"] = miles(max(x["tokens_prompt"] + x["tokens_cache"] for x in rs))
    M["QwCache"] = miles(statistics.median(x["tokens_cache"] for x in rs))
    medias = {m: statistics.mean(x["segundos"] for x in rs if x["modo"] == m) for m in ("sin_pensar", "pensar")}
    M["QwSinMedia"] = coma(medias["sin_pensar"])
    M["QwPenMedia"] = coma(medias["pensar"])
    M["QwBancoHoras"] = coma(len(banco) * sum(medias.values()) / 3600)
    # tiempos del kernel: el log de Kaggle es una lista JSON de {time, data}
    log = json.loads((q / "rcp-espacial-qwen-linea-base.log").read_text(encoding="utf-8", errors="replace"))
    t_listo = next(x["time"] for x in log if "servidor listo" in x.get("data", ""))
    t_fin = next(x["time"] for x in log if x.get("data", "").strip() == "LISTO")
    M["QwListoMin"] = coma(t_listo / 60)
    M["QwFinMin"] = coma(t_fin / 60)
    M["QwDescargaMin"] = coma(info["descarga_min"])
    M["QwHorasMin"] = f"{60 * info['horas']:.0f}"
    zona = [x for x in rs if tipo_de[x["id"]] == "zona_rcp"]
    M["QwZonaSegPen"] = coma(statistics.median(x["segundos"] for x in zona if x["modo"] == "pensar"))
    figura_tiempos(rs, tipo_de)


def figura_tiempos(rs, tipo_de):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    orden = ["planta", "pieza_de_objeto", "junto_a", "contar", "ruta", "zona_rcp"]
    plt.rcParams.update({"font.size": 9, "font.family": "serif"})
    fig, ax = plt.subplots(figsize=(5.6, 2.2))
    for modo, mk, col, dy in (("sin_pensar", "o", "0.55", 0.12), ("pensar", "s", "0.1", -0.12)):
        for i, t in enumerate(orden):
            ys = [x["segundos"] for x in rs if x["modo"] == modo and tipo_de[x["id"]] == t]
            ax.scatter(ys, [len(orden) - 1 - i + dy] * len(ys), marker=mk, s=18, color=col,
                       label=("sin pensar" if modo == "sin_pensar" else "pensando") if i == 0 else None)
    ax.set_yticks(range(len(orden)), [NOMBRE_TIPO[t] for t in orden][::-1])
    ax.set_xlabel("segundos por respuesta (Qwen3.8-27B en 2×T4)")
    ax.set_xlim(0, 80)
    ax.legend(loc="upper right", fontsize=8, frameon=False)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(SALIDA / "fig_qwen_tiempos.pdf")
    plt.close(fig)


# ------------------------------------------------------------------ demo del orquestador

def demo(M, arbol):
    esc = json.loads((RES / "demo_orquestador" / "escenario.json").read_text(encoding="utf-8"))
    dist = esc["distancias_m"]
    M["DmPdosPuno"] = coma(dist["P2"]["a_P1"])
    M["DmPdosDea"] = coma(dist["P2"]["a_DEA"])
    M["DmPtresPuno"] = coma(dist["P3"]["a_P1"])
    M["DmPtresDea"] = coma(dist["P3"]["a_DEA"])
    M["DmDeaPuno"] = coma(dist["DEA"]["a_P1"])
    t = esc["plan"]["tiempos_s"]
    M["DmLlegaComp"] = coma(t["llega_quien_comprime"])
    M["DmLlegaDea"] = coma(t["llega_dea"])
    M["DmMeta"] = esc["plan"]["meta"]
    M["DmRutaPdos"] = " $\\to$ ".join(esc["rutas_piezas"]["P2"])
    M["DmRutaPtres"] = " $\\to$ ".join(esc["rutas_piezas"]["P3"])
    z3 = esc["zonas"]["z3"]
    M["DmZtres"] = f"{coma(z3['largo_m'], 2)}$\\times${coma(z3['ancho_m'], 2)}"
    texto = (RES / "demo_orquestador" / "prompt.txt").read_text(encoding="utf-8")
    M["DmPromptCar"] = miles(len(texto))
    # partes del prompt: la memoria (capa fija) y los hechos (capa viva), entre sus marcas
    mem = texto.split("=== MEMORIA DEL GRAFO DEL MUNDO ===\n")[1].split("\n=== FIN DE LA MEMORIA ===")[0]
    hec = texto.split("=== HECHOS DEL MOMENTO ===\n")[1].split("\n=== FIN DE LOS HECHOS ===")[0]
    M["DmCarMemoria"] = miles(len(mem))
    M["DmCarHechos"] = miles(len(hec))
    M["DmPctMemoria"] = f"{100 * len(mem) / len(texto):.0f}"
    M["DmLineasHechos"] = len(hec.splitlines())
    M["DmPisoSim"] = f"{t['llega_dea'] + 7:.0f}"     # video_demo: t_bajar = t_DEA + 4 s, más 3 s de maniobra
    figura_demo(esc, arbol)
    resultados_qwen(M, esc)


def resultados_qwen(M, esc):
    """Lo que respondió Qwen en la demo (respuestas.jsonl), la revisión del código (demo.validar), un extracto literal
    del razonamiento y los cuadros del video."""
    import textwrap
    from orquestador import demo as dm
    d = RES / "demo_orquestador"
    archivo = d / "respuestas.jsonl"
    if not archivo.exists():
        return
    rs = {r["modo"]: r for r in map(json.loads, archivo.read_text(encoding="utf-8").splitlines())}
    g = pickle.loads((RAIZ / "trabajo" / "demo_orquestador" / "verdad.pkl").read_bytes())["arbol"]
    # la lectura del prompt en frío sale del log del servidor (prompt eval time de la primera tarea)
    lectura = None
    for linea in (d / "llama-server.log").read_text(encoding="utf-8", errors="replace").splitlines():
        if "prompt eval time" in linea and lectura is None:
            lectura = float(linea.split("prompt eval time =")[1].split("ms")[0]) / 1000
    M["DmLecturaSeg"] = coma(lectura)
    for modo, k in (("pensar", "Pen"), ("sin_pensar", "Sin")):
        r = rs[modo]
        checks, dec = dm.validar(esc, r["respuesta"], g)
        n = Counter(e for e, _ in checks)
        M[f"Dm{k}Seg"] = coma(r["segundos"], 2)
        M[f"Dm{k}SegRedondo"] = f"{r['segundos']:.0f}"
        M[f"Dm{k}TokSal"] = miles(r["tokens_salida"])
        M[f"Dm{k}TokS"] = coma(r["tok_s"])
        M[f"Dm{k}TokPrompt"] = miles(r["tokens_prompt"] + r["tokens_cache"])
        M[f"Dm{k}Cache"] = miles(r["tokens_cache"])
        M[f"Dm{k}Ok"], M[f"Dm{k}Aviso"], M[f"Dm{k}Rechazo"] = n["ok"], n["aviso"], n["rechazo"]
        M[f"Dm{k}Accion"] = dec["lugar_rcp"]["accion"].replace("_", "\\_")
        M[f"Dm{k}Zona"] = dec["lugar_rcp"]["zona"]
        M[f"Dm{k}Ruta"] = " $\\to$ ".join(dec["ruta_dea"])
        M[f"Dm{k}Para"] = ", ".join(m["para"] for m in dec["mensajes"])
        M[f"Dm{k}Riesgos"] = len(dec["riesgos"])
        for m in dec["mensajes"]:
            M[f"Dm{k}Msj{m['para'].replace('P2', 'Dos').replace('P3', 'Tres').replace('P4', 'Cuatro')}"] = tex(m["texto"])
        checks_tex = [f"\\est{{{e.upper()}}} {x}".replace("_", "\\_").replace("→", "$\\to$").replace("×", "$\\times$")
                      .replace("[", "").replace("]", "").replace("'", "")
                      for e, x in checks]
        (SALIDA / f"demo_revision_{modo}.tex").write_text(
            "\\begin{itemize}[leftmargin=*,itemsep=0pt,parsep=0pt,topsep=2pt]\n"
            + "\n".join(f"  \\item {c}" for c in checks_tex) + "\n\\end{itemize}\n", encoding="utf-8")
    M["DmSinFrio"] = f"{rs['sin_pensar']['segundos'] + lectura:.0f}"
    # extracto literal del razonamiento pensando: solo se agregan saltos de línea para que quepa
    t = rs["pensar"]["razonamiento"]
    trozos = []
    for ini, fin in (("   - But P2 is alone arriving", "lower P1 to the floor."),
                     ("     - Let me count words", "That's 25. OK.")):
        i = t.index(ini)
        j = t.index(fin, i) + len(fin)
        trozos.append(t[i:j])
    lineas = []
    for trozo in trozos:
        for l in trozo.splitlines():
            sangria = len(l) - len(l.lstrip())
            lineas += textwrap.wrap(l, 98, initial_indent="", subsequent_indent=" " * (sangria + 2),
                                    drop_whitespace=True, replace_whitespace=False) or [""]
        lineas.append("[...]")
    (SALIDA / "demo_razonamiento.txt").write_text("\n".join(lineas[:-1]) + "\n", encoding="utf-8")
    cuadros = RAIZ / "trabajo" / "demo_orquestador" / "cuadros"
    for origen, destino in (("cuadro_3.png", "fig_video_t20.png"), ("cuadro_7.png", "fig_video_t343.png")):
        if (cuadros / origen).exists():
            shutil.copy(cuadros / origen, SALIDA / destino)
    # el grafo vivo y la composición del prompt los dibuja orquestador/grafo_vivo.py
    figuras = d / "figuras"
    for origen, destino in (("grafo_vivo_fotos.png", "fig_grafo_vivo_fotos.png"),
                            ("grafo_vivo_lectura.png", "fig_grafo_vivo_lectura.png")):
        if (figuras / origen).exists():
            shutil.copy(figuras / origen, SALIDA / destino)


def figura_demo(esc, arbol):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    v = pickle.loads((RAIZ / "trabajo" / "demo_orquestador" / "verdad.pkl").read_bytes())
    gr = v["grillas"][0]
    gg = gr["g"]
    img = np.ones(gr["reg"].shape + (3,))
    img[gr["reg"] > 0] = 0.93
    img[gr["obst"]] = 0.62
    img[gr["peligro"]] = 0.35
    borde = np.zeros(gr["reg"].shape, bool)
    r = gr["reg"]
    borde[:-1] |= (r[:-1] != r[1:]) & (r[:-1] > 0) & (r[1:] > 0)
    borde[:, :-1] |= (r[:, :-1] != r[:, 1:]) & (r[:, :-1] > 0) & (r[:, 1:] > 0)
    img[borde] = 0.75
    ext = [gg.x0, gg.x0 + gg.nx * 0.05, gg.y0, gg.y0 + gg.ny * 0.05]
    plt.rcParams.update({"font.size": 8, "font.family": "serif"})
    fig, ax = plt.subplots(figsize=(7.0, 5.0))
    ax.imshow(img, origin="lower", extent=ext, interpolation="nearest")
    nodo = {x["id"]: x for x in arbol["nodos"]}
    for p in v["piezas"]:
        if p["planta"] != 0:
            continue
        cs = [x["centro"] for x in arbol["nodos"] if x["tipo"] == "area" and x["pieza"] == p["nombre"]]
        if cs:
            c = np.mean(cs, 0)
            ax.text(c[0], c[1] + 0.45, p["nombre"], fontsize=7.5, ha="center", color="0.25", style="italic")
    for z in v["zonas"]:
        if z["planta"] == 0:
            e = np.array(z["esquinas"] + z["esquinas"][:1])
            fuerte = z["id"] == "z3"
            ax.fill(e[:, 0], e[:, 1], color="#0891b2", alpha=0.35 if fuerte else 0.12)
            ax.plot(e[:, 0], e[:, 1], color="#0e7490", lw=1.4 if fuerte else 0.6)
            ax.text(*z["centro"], z["id"], fontsize=7, color="#0e7490", ha="center", va="center",
                    weight="bold" if fuerte else "normal")
    p2 = np.array(esc["rutas"]["P2"])
    p3 = np.array(esc["rutas"]["P3"])
    ax.plot(p3[:, 0], p3[:, 1], color="#b45309", lw=2.0, label="ruta de P3 (trae el DEA)")
    ax.plot(p2[:, 0], p2[:, 1], color="#1d4ed8", lw=1.6, ls="--", label="ruta de P2 (comprime)")
    pac = esc["paciente_xy"]
    ax.plot(*pac, marker="o", ms=10, color="#dc2626", mec="white", mew=1.2)
    ax.annotate("P1: pérdida de pulso,\nacostado en la cama", pac, xytext=(pac[0] + 0.5, pac[1] + 1.6),
                fontsize=7.5, arrowprops=dict(arrowstyle="-", lw=0.6))
    for k, col, dx, dy in (("P2", "#1d4ed8", 0.25, -0.55), ("P3", "#b45309", -0.2, 0.6)):
        xy = esc["pos"][k]
        ax.plot(*xy, marker="o", ms=8, color=col, mec="white", mew=1.2)
        ax.text(xy[0] + dx, xy[1] + dy, k, fontsize=9, weight="bold", color=col)
    dea = esc["dea"]["pos"]
    ax.plot(dea[0], dea[1], marker="s", ms=8, color="#16a34a", mec="white", mew=1.2)
    ax.text(dea[0] - 0.35, dea[1] + 0.3, "DEA", fontsize=8.5, weight="bold", color="#15803d", ha="right")
    jc = esc["junto_cama"]
    ax.annotate("z3: zona junto a la cama\n(espacio justo)", (jc[0], jc[1]), xytext=(jc[0] - 4.2, jc[1] - 1.7),
                fontsize=7.5, arrowprops=dict(arrowstyle="-", lw=0.6))
    xs = np.concatenate([p2[:, 0], p3[:, 0], [pac[0], dea[0]]])
    ys = np.concatenate([p2[:, 1], p3[:, 1], [pac[1], dea[1]]])
    ax.set_xlim(xs.min() - 2.2, xs.max() + 2.6)
    ax.set_ylim(ys.min() - 2.0, ys.max() + 1.3)
    ax.set_aspect("equal")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=2, fontsize=7.5, frameon=False)
    fig.tight_layout()
    fig.savefig(SALIDA / "fig_demo_plano.png", dpi=220)
    plt.close(fig)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    SALIDA.mkdir(exist_ok=True)
    M = Macros()
    hypersim(M)
    arbol = arbol_hm3d(M)
    redes(M)
    banco_y_qwen(M)
    demo(M, arbol)
    M.escribir(SALIDA / "cifras_reales.tex")
    print("\n".join(M.lineas))


if __name__ == "__main__":
    main()
