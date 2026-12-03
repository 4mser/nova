"""Figuras, tablas y cifras del capitulo 4 (personas y aviso). Correr desde la raiz del repo:

    python docs/diagrama/gen_cap4.py

No corre ninguna red. Tiene dos partes:

1. La huella: la escena sintetica de tests/test_geometria.py con una persona acostada en el piso (EN_PISO) y el
   nucleo real (estado_mundo.construir_estado). La escena sale de un trazado de rayos.
2. El ejemplo con la foto 1: el estado del mundo guardado de la foto 1 de la vuelta del 25-11 y personas simuladas
   (P1, A, B y el DEA), con el monitor de personas.py y el generador de aviso.py tal como estan en el repo.

Escribe en gen/: fig_huella.png, fig_ejemplo.png, cifras_cap4.tex, las filas tab4_*.tex (entran con \\filasgen) y
los textos literales problema_p1.pddl y dominio_rcp.pddl (entran con \\VerbatimInput).
"""
import importlib.util
import json
import math
import sys
from itertools import permutations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Patch, Polygon, Rectangle  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
GEN = Path(__file__).resolve().parent / "gen"
FOTO = RAIZ / "resultados" / "vivo_20261125_111249_896"
sys.path.insert(0, str(RAIZ))
import aviso as av  # noqa: E402
import caminos  # noqa: E402
import estado_mundo as em  # noqa: E402
import personas as pe  # noqa: E402

spec = importlib.util.spec_from_file_location("test_geometria", RAIZ / "tests" / "test_geometria.py")
tg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tg)


def coma(x, nd=2):
    s = f"{x:.{nd}f}"
    if float(s) == 0:
        s = s.lstrip("-")
    return s.replace(".", ",")


def tex(s):
    """Texto literal del codigo -> LaTeX (escapa los caracteres especiales)."""
    rep = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
           "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(rep.get(c, c) for c in str(s))


def cal(q):
    return coma(q, 2).rstrip("0").rstrip(",")


def tt(s):
    return r"\texttt{" + tex(s) + "}"


def punto(p):
    return "(" + "; ".join(coma(v, 2 if round(v, 1) != v else 1).replace("-", "−") for v in p) + ")"


def filas(nombre, rows):
    with open(GEN / nombre, "w", encoding="utf-8") as f:
        f.write("% generado por gen_cap4.py: no editar a mano\n")
        for r in rows:
            f.write(" & ".join(r) + r" \\" + "\n")


GEN.mkdir(exist_ok=True)
cifras = {}

# =============================================================== 1. la huella (escena sintetica)
m = tg.escena(cajas=tg.EN_PISO)
e, ex = em.construir_estado(m, {"nombre": "sintetica"})
g = ex["grilla"]
libre, huella, ocupado, peligro, persona = (ex[k] for k in ("libre", "huella_paciente", "ocupado", "peligro",
                                                             "persona"))
C2 = em.CELDA ** 2
p = e["paciente"]
z = e["candidatos_rcp"][0]
assert p is not None and p["sobre"]["categoria"] == "suelo"
assert not (libre & huella).any(), "una celda no puede ser libre y huella a la vez"
assert z["distancia_referencia_m"] < 0.7

# con la regla anterior, el piso bajo el paciente se sumaba a lo libre
antes = (persona & ~ocupado & ~peligro) & ~libre
instr = next(t for t in e["instrucciones"] if "ahi mismo" in t)

clase = np.zeros(libre.shape, np.uint8)          # 0 desconocido
clase[libre] = 1
clase[huella] = 2
clase[ocupado] = 3
colores = np.array([[0.80, 0.80, 0.80], [1.0, 1.0, 1.0], [1.0, 1.0, 1.0], [0.15, 0.15, 0.15]])
x0, x1, y0, y1 = g.extent()

fig, ax = plt.subplots(figsize=(6.2, 5.0), dpi=220)
ax.imshow(colores[clase], origin="lower", extent=[x0, x1, y0, y1], interpolation="nearest")
yy, xx = np.mgrid[0:libre.shape[0], 0:libre.shape[1]]
cx, cy = g.centro(xx, yy)
ax.contourf(cx, cy, huella.astype(float), levels=[0.5, 1.5], colors="none", hatches=["////"])
ax.contour(cx, cy, huella.astype(float), levels=[0.5], colors="black", linewidths=0.6)
bx0, bx1, by0, by1 = tg.EN_PISO[0][:4]
ax.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, lw=0.8, ls=":", color="black"))
ax.add_patch(Polygon(z["esquinas"], closed=True, fill=False, lw=1.4, ls="--", color="black"))
ax.plot([0], [0], marker="^", ms=7, color="black")
ax.annotate("cámara", (0, 0), xytext=(0.12, -0.05), fontsize=8, va="top")
t = p["torso"]
ax.plot([t[0]], [t[1]], marker="+", ms=8, mew=1.2, color="black")
esq = np.array(z["esquinas"])
ax.annotate("zona 1", esq[esq[:, 0].argmax()] + np.array([0.06, -0.05]), fontsize=8)
ax.set_xlim(-2.0, 3.0)
ax.set_ylim(-0.3, 4.5)
ax.set_aspect("equal")
ax.set_xlabel("x (m), a la derecha", fontsize=8)
ax.set_ylabel("y (m), hacia adelante", fontsize=8)
ax.tick_params(labelsize=7)
ley = [Patch(facecolor="white", edgecolor="black", lw=0.5, label="libre (piso visto)"),
       Patch(facecolor=(0.8, 0.8, 0.8), edgecolor="black", lw=0.5, label="desconocido"),
       Patch(facecolor="white", edgecolor="black", hatch="////", lw=0.5, label="huella del paciente"),
       Patch(facecolor=(0.15, 0.15, 0.15), edgecolor="black", lw=0.5, label="ocupado (silla, paredes)")]
ax.legend(handles=ley, loc="upper left", fontsize=7, frameon=True, framealpha=1, edgecolor="black",
          bbox_to_anchor=(1.01, 1.0), borderaxespad=0)
fig.tight_layout()
fig.savefig(GEN / "fig_huella.png", bbox_inches="tight")
plt.close(fig)

cifras.update({
    "CuatroLibre": coma(libre.sum() * C2),
    "CuatroHuella": coma(huella.sum() * C2),
    "CuatroAntes": coma(antes.sum() * C2),
    "CuatroZonaDist": coma(z["distancia_referencia_m"]),
    "CuatroZonaLargo": coma(z["largo_m"], 1),
    "CuatroZonaAncho": coma(z["ancho_m"], 1),
    "CuatroTorsoX": coma(t[0]),
    "CuatroTorsoY": coma(t[1]),
    "CuatroAltCam": coma(e["marco"]["altura_camara_m"]),
    "CuatroInstr": tex(instr),
})

# =============================================================== 2. el ejemplo con la foto 1
mundo = json.loads((FOTO / "estado_del_mundo.json").read_text(encoding="utf-8"))
T_EVENTO = 40.0
POS = {"P1": ((0.4, 2.2, 0.12), "acostado", "paciente"),
       "A": ((1.1, 1.0, 0.0), "de pie", "ayudante"),
       "B": ((-0.6, 4.3, 0.0), "de pie", "ayudante")}
DEA = {"id": "dea", "pos": (0.0, 0.0, 0.9)}


def medicion(s, valor, calidad=0.95):
    return dict(v=1, tipo="medicion", est="reloj-1", t=int(s * 1000), trip="P1", sensor="pulso", valor=valor,
                unidad="lpm", calidad=calidad)


def perdida(s, calidad=0.9):
    return dict(v=1, tipo="evento", est="reloj-1", t=int(s * 1000), trip="P1", evento="perdida_pulso",
                calidad=calidad)


def posicion(trip, s):
    pos, postura, _ = POS[trip]
    return dict(v=1, tipo="posicion", est="camara-1", t=int(s * 1000), trip=trip, pos=list(pos), marco="piso",
                fuente="simulado", incert_m=0.3, postura=postura)


# ---- el piso de la foto 1: los caminos van por la grilla, esquivando muebles, y no en linea recta
m1 = dict(np.load(FOTO / "mapas.npz", allow_pickle=False))
info1 = json.loads((FOTO / "info.json").read_text())
e1, ex1 = em.construir_estado(m1, info1)
g1 = ex1["grilla"]
assert abs(e1["marco"]["altura_camara_m"] - mundo["marco"]["altura_camara_m"]) < 1e-6
CONOCIDO1 = ex1["libre"] | ex1["ocupado"]
SIN_CAMINO = set()       # pares para los que no hubo camino y se uso la recta: se informan, no se esconden


def camino(a, b):
    metros, modo = caminos.distancia_por_piso(g1, ex1["ocupado"], ex1["peligro"], a, b, conocido=CONOCIDO1)
    if modo != "piso":
        SIN_CAMINO.add((tuple(a), tuple(b)))
    return metros


def ruta(a, b):
    return caminos.ruta_por_piso(g1, ex1["ocupado"], ex1["peligro"], a, b, conocido=CONOCIDO1)[0]


# ---- linea de tiempo del monitor
LINEA = [(0, medicion(0, 72)), (20, medicion(20, 150)), (25, medicion(25, 80)), (35, medicion(35, 80)),
         (40, medicion(40, 0, 0.9)), (40, perdida(40))]
NIVEL = {"normal": "normal", "atencion": "atención", "aviso": "aviso", "sin_dato": "sin dato",
         "sospecha_paro": "sospecha de paro"}


def devuelve(r, descartado):
    if descartado:
        return "nada: fuera de 20--250~lpm, se descarta (" + tt("descartados") + " sube a 1)"
    if not r:
        return "nada"
    out = []
    for ev in r:
        s = tt(ev["tipo"])
        if "nivel" in ev:
            s += ", nivel " + NIVEL[ev["nivel"]]
        out.append(s)
    return "; ".join(out)


mon = pe.Monitor()
rows = []
for s, msg in LINEA:
    d0 = mon.descartados
    r = mon.procesar(msg, ahora=s)
    gp = mon.gemelos["P1"]
    if msg["tipo"] == "medicion":
        llega = f"pulso {msg['valor']}, calidad {cal(msg['calidad'])}"
    else:
        llega = "evento " + tt(msg["evento"]) + f", calidad {cal(msg['calidad'])}"
    rows.append([str(s), llega, devuelve(r, mon.descartados > d0), NIVEL[gp.nivel["pulso"]], NIVEL[gp.estado]])
assert mon.gemelos["P1"].estado == "sospecha_paro"
assert mon.gemelos["P1"].nivel["pulso"] == "normal"

# lo mismo sin el evento: el monitor solo nota que el pulso dejo de llegar
sin_ev = pe.Monitor()
for s, msg in LINEA[:-1]:
    sin_ev.procesar(msg, ahora=s)
t_sd = next(s for s in range(41, 600) if sin_ev.revisar(float(s)))
gs = sin_ev.gemelos["P1"]
rows.append([r"\emph{" + str(t_sd) + "}", r"\emph{nada más (sin el evento)}",
             r"\emph{" + tt("sin_datos") + f", {t_sd - 35}~s después de la última lectura válida" + "}",
             r"\emph{" + NIVEL[gs.nivel["pulso"]] + "}", r"\emph{" + NIVEL[gs.estado] + "}"])
filas("tab4_monitor.tex", rows)
cifras["CuatroSinDatoT"] = str(t_sd)
cifras["CuatroSinDatoEstado"] = NIVEL[gs.estado]

# ---- posiciones (simuladas, con t_pos = el instante del evento)
for trip in POS:
    mon.procesar(posicion(trip, T_EVENTO), ahora=T_EVENTO)
    mon.gemelos[trip].rol = POS[trip][2]
gem = mon.gemelos
plan = av.planificar(mundo, gem, "P1", ahora=T_EVENTO, dea=DEA, camino=camino)
assert plan["meta"] == "G0" and not plan["relajaciones"]

# las dos asignaciones posibles, con las mismas cuentas de aviso.resolver (por el piso y, para comparar, en recta)
pp = POS["P1"][0]
asig = []
for comp, trae in permutations(["A", "B"], 2):
    d_comp = camino(POS[comp][0], pp)
    d_dea = camino(POS[trae][0], DEA["pos"]) + camino(DEA["pos"], pp)
    r_comp = av._dist(POS[comp][0], pp)
    r_dea = av._dist(POS[trae][0], DEA["pos"]) + av._dist(DEA["pos"], pp)
    asig.append(dict(comp=comp, trae=trae, d_comp=d_comp, t_comp=d_comp / av.VEL_M_S, d_dea=d_dea,
                     t_dea=d_dea / av.VEL_M_S + av.T_TOMAR_DEA_S, r_comp=r_comp, r_dea=r_dea,
                     tr_comp=r_comp / av.VEL_M_S, tr_dea=r_dea / av.VEL_M_S + av.T_TOMAR_DEA_S))
elegida = next(a for a in asig if a["comp"] == plan["roles"]["comprime"] and a["trae"] == plan["roles"]["trae_dea"])
otra = next(a for a in asig if a is not elegida)
assert round(elegida["t_comp"], 1) == plan["tiempos_s"]["llega_quien_comprime"]
assert round(elegida["t_dea"], 1) == plan["tiempos_s"]["llega_dea"]
rows = []
for i, a in enumerate(asig, 1):
    nom = f"{i} (elegida)" if a is elegida else str(i)
    rows.append([nom, f"{a['comp']}, a {coma(a['d_comp'], 1)}~m", f"{coma(a['t_comp'], 1)}~s",
                 f"{a['trae']}, {coma(a['d_dea'], 1)}~m", f"{coma(a['t_dea'], 1)}~s"])
filas("tab4_asignaciones.tex", rows)

ROL = {"comprime": "comprime", "trae_dea": "trae el DEA", "releva": "releva"}
filas("tab4_instrucciones.tex", [[i["para"], ROL.get(i["rol"], tex(i["rol"])), tex(i["texto"])] for i in plan["instrucciones"]])


def como_sale(a):
    partes = ["automático" if a.get("automatico") else "por voz"]
    if a.get("sentido") == "difusion":
        partes.append("difusión, a todos")
    if a.get("simulado"):
        partes.append("simulado")
    return ", ".join(partes)


rows = []
for a in plan["avisos"]:
    txt = tex(a["texto"])
    if a.get("mensaje"):
        txt += r" Mensaje: \texttt{" + tex(json.dumps(a["mensaje"], ensure_ascii=False)) + "}"
    if a["destino"] == "notife":
        txt += f" ({len(a['texto'])} de {av.NOTIFE_MAX} caracteres)"
    rows.append([tt(a["destino"]), como_sale(a), txt])
filas("tab4_avisos.tex", rows)
notife = next(a for a in plan["avisos"] if a["destino"] == "notife")
assert len(notife["texto"]) <= av.NOTIFE_MAX

(GEN / "problema_p1.pddl").write_text(plan["problema"] + "\n", encoding="utf-8")
(GEN / "dominio_rcp.pddl").write_text(av.DOMINIO_PDDL + "\n", encoding="utf-8")
largo_pddl = max(len(x) for x in (av.DOMINIO_PDDL + "\n" + plan["problema"]).splitlines())


# ---- la escalera de metas con el mismo caso
def caso(sin=(), vieja=(), sin_pos=(), dea=DEA):
    mc = pe.Monitor()
    mc.procesar(perdida(T_EVENTO), ahora=T_EVENTO)
    for trip in POS:
        if trip in sin:
            continue
        if trip not in sin_pos:
            mc.procesar(posicion(trip, T_EVENTO - 20 if trip in vieja else T_EVENTO), ahora=T_EVENTO)
        mc.gemelo(trip).rol = POS[trip][2]
    return av.planificar(mundo, mc.gemelos, "P1", ahora=T_EVENTO, dea=dea, camino=camino)


CASOS = [("A y B ubicados, DEA conocido", caso()),
         ("A y B ubicados, DEA desconocido", caso(dea=None)),
         ("Solo A, DEA conocido", caso(sin=("B",))),
         ("La cámara vio a A y B hace 20~s", caso(vieja=("A", "B"))),
         ("La cámara perdió a P1", caso(sin_pos=("P1",)))]
rows = []
for nombre, r in CASOS:
    roles = "; ".join(f"{ROL.get(k, tex(k))}: {v}" for k, v in r["roles"].items()) or "ninguno"
    relaj = "; ".join(tex(x) for x in r["relajaciones"]) or "--"
    rows.append([nombre, r["meta"], roles, relaj])
filas("tab4_escalera.tex", rows)
assert [r["meta"] for _, r in CASOS] == ["G0", "G1", "G1", "G2", "G3"]
voz_g3 = next(a["texto"] for a in CASOS[-1][1]["avisos"] if a["destino"] == "voz")
notife_g3 = next(a["texto"] for a in CASOS[-1][1]["avisos"] if a["destino"] == "notife")

cifras.update({
    "CuatroPpos": punto(POS["P1"][0]), "CuatroApos": punto(POS["A"][0]), "CuatroBpos": punto(POS["B"][0]),
    "CuatroDEApos": punto(DEA["pos"]),
    "CuatroAltCamUno": coma(mundo["marco"]["altura_camara_m"]),
    "CuatroTEvento": str(int(T_EVENTO)),
    "CuatroMeta": plan["meta"],
    "CuatroComp": elegida["comp"], "CuatroTrae": elegida["trae"],
    "CuatroTComp": coma(elegida["t_comp"], 1), "CuatroTDea": coma(elegida["t_dea"], 1),
    "CuatroRectaComp": coma(elegida["r_comp"], 1), "CuatroCaminoComp": coma(elegida["d_comp"], 1),
    "CuatroRectaDea": coma(elegida["r_dea"], 1), "CuatroCaminoDea": coma(elegida["d_dea"], 1),
    "CuatroTRectaComp": coma(elegida["tr_comp"], 1), "CuatroTRectaDea": coma(elegida["tr_dea"], 1),
    "CuatroSinCamino": str(len(SIN_CAMINO)),
    "CuatroGanaRecta": min(asig, key=lambda x: (round(x["tr_comp"], 1), x["tr_dea"]))["comp"],
    "CuatroASalidaCm": str(round(100 * math.hypot(*(np.array(ruta(POS["A"][0], pp)[1]) - np.array(POS["A"][0][:2]))))),
    "CuatroARecta": coma(next(x for x in asig if x["comp"] == "A")["r_comp"], 1),
    "CuatroACamino": coma(next(x for x in asig if x["comp"] == "A")["d_comp"], 1),
    "CuatroTCompOtra": coma(otra["t_comp"], 1), "CuatroTDeaOtra": coma(otra["t_dea"], 1),
    "CuatroVel": coma(av.VEL_M_S, 1), "CuatroTomarDea": coma(av.T_TOMAR_DEA_S, 0),
    "CuatroFrescura": coma(av.FRESCURA_S, 0), "CuatroFrescuraPaciente": coma(av.FRESCURA_PACIENTE_S, 0),
    "CuatroNotifeMax": str(av.NOTIFE_MAX),
    "CuatroNotifeLargo": str(len(notife["texto"])),
    "CuatroVozGtres": tex(voz_g3), "CuatroNotifeGtres": tex(notife_g3),
})

# ---- figura: la planta de la foto 1 con las personas simuladas
clase = np.zeros(ex1["libre"].shape, np.uint8)
clase[ex1["libre"]] = 1
clase[ex1["ocupado"]] = 3
fig, ax = plt.subplots(figsize=(5.4, 5.6), dpi=220)
ax.imshow(colores[clase], origin="lower", extent=g1.extent(), interpolation="nearest")
for o in mundo["superficies"] + mundo["objetos"]:
    if o["categoria"] == "suelo":
        continue
    rot = o["nombre"] + (" (techo)" if o["altura_min_m"] >= 1.5 else "")
    ax.text(o["centro"][0], o["centro"][1], rot, fontsize=6, ha="center", va="center", color="black",
            bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="0.5", lw=0.4, alpha=0.85))
D = np.array(DEA["pos"][:2])
P = np.array(POS["P1"][0][:2])
quien = {k: np.array(POS[k][0][:2]) for k in POS}
c, tr = quien[elegida["comp"]], quien[elegida["trae"]]
def trazo(*puntos, **kw):
    """Dibuja el camino por el piso entre puntos consecutivos (en recta solo si no hubo camino)."""
    seg = []
    for a, b in zip(puntos, puntos[1:]):
        seg += ruta(a, b) if not seg else ruta(a, b)[1:]
    ax.plot(*zip(*seg), color="black", **kw)


trazo(c, P, lw=1.8)
trazo(tr, D, P, lw=1.8)
c2, tr2 = quien[otra["comp"]], quien[otra["trae"]]
trazo(c2, P, lw=0.9, ls=":")
trazo(tr2, D, lw=0.9, ls=":")
ax.plot(*P, marker="X", ms=9, color="black")
ax.annotate("P1", P, xytext=(6, -10), textcoords="offset points", fontsize=8, weight="bold")
for k in ("A", "B"):
    ax.plot(*quien[k], marker="o", ms=7, color="black")
    ax.annotate(k, quien[k], xytext=(6, 4), textcoords="offset points", fontsize=8, weight="bold")
ax.plot(*D, marker="s", ms=8, mfc="white", mec="black", mew=1.2)
ax.annotate("DEA, junto\na la cámara", D, xytext=(8, -14), textcoords="offset points", fontsize=7)
ax.set_aspect("equal")
ax.set_xlabel("x (m), a la derecha", fontsize=8)
ax.set_ylabel("y (m), hacia adelante", fontsize=8)
ax.tick_params(labelsize=7)
ley = [Patch(facecolor="white", edgecolor="black", lw=0.5, label="libre (piso visto)"),
       Patch(facecolor=(0.8, 0.8, 0.8), edgecolor="black", lw=0.5, label="desconocido"),
       Patch(facecolor=(0.15, 0.15, 0.15), edgecolor="black", lw=0.5, label="ocupado"),
       plt.Line2D([], [], color="black", lw=1.8, label="asignación elegida"),
       plt.Line2D([], [], color="black", lw=0.9, ls=":", label="la otra asignación")]
ax.legend(handles=ley, loc="upper left", fontsize=7, frameon=True, framealpha=1, edgecolor="black",
          bbox_to_anchor=(1.01, 1.0), borderaxespad=0)
fig.tight_layout()
fig.savefig(GEN / "fig_ejemplo.png", bbox_inches="tight")
plt.close(fig)

with open(GEN / "cifras_cap4.tex", "w", encoding="utf-8") as f:
    f.write("% generado por gen_cap4.py: no editar a mano\n")
    for k, v in cifras.items():
        f.write(f"\\newcommand\\{k}{{{v}}}\n")
print(json.dumps(cifras, ensure_ascii=False, indent=1))
print("tramos sin camino (se uso la recta):", sorted(SIN_CAMINO))
print("linea PDDL mas larga:", largo_pddl, "caracteres")
