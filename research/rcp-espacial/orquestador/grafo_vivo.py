"""Grafo vivo de la demo: cómo cambia el grafo del mundo segundo a segundo y qué parte de él lee el orquestador.

    python -m orquestador.grafo_vivo     # resultados/demo_orquestador/grafo_vivo.{json,html} y figuras/grafo_vivo_*.png

Dos capas, como en el diseño (INHerit-SG: nodos persistentes + eventos a dos velocidades):
- Fija: el árbol de la casa (casa → planta → pieza → área → objeto, zonas de RCP, «conecta_con»). Se pasa a texto una
  vez (depto/arbol.memoria) y en el servidor del LLM queda en la caché de prefijo.
- Viva: los gemelos de las personas y el DEA. No se anima a mano: la mueve el mismo personas.Monitor del sistema con
  mensajes del contrato (posición cada 0,1 s tomada de la simulación del video, pérdida de pulso del reloj de P1 en
  t = 0, pulso normal antes). Lo que el orquestador lee de esta capa son unas pocas líneas de «hechos».

El Qwen de la demo leyó los hechos de t = 0 (demo.hechos, el texto exacto que recibió) y respondió a los 327 s; aquí
se ve todo lo que cambió mientras pensaba. `hechos_en` arma los hechos de cualquier instante con el mismo estilo,
para comparar lo que leyó con lo que diría el grafo en ese momento.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

PASO_S = 0.1           # paso de la simulación para detectar cambios de pieza
PERMANENCIA_S = 0.4    # una pieza cuenta si la persona sigue en ella al menos esto (evita parpadeos en las puertas)
ORDEN_PIEZAS = ["living 1", "cocina 2", "pieza 1", "pieza 2", "pieza 4", "dormitorio 1"]


# ---------------------------------------------------------------- capa viva con el Monitor real

def _mensajes(t, sim, est, p4_pos):
    """Mensajes del contrato en el instante t (segundos desde la alerta)."""
    ms = int((AHORA + t) * 1000)
    msgs = []
    p1 = est["p1_pose"][:3, 3]
    msgs.append(dict(tipo="posicion", trip="P1", t=ms, pos=[float(p1[0]), float(p1[1]), float(p1[2] - sim.z0)],
                     marco="piso", fuente="video", incert_m=0.3, postura="acostado"))
    p2 = est["p2_xy"]
    postura2 = "arrodillado" if est["p2_rodillas"] else "de pie"
    msgs.append(dict(tipo="posicion", trip="P2", t=ms, pos=[float(p2[0]), float(p2[1]), 0.0], marco="piso",
                     fuente="video", incert_m=0.3, postura=postura2))
    p3 = est["p3_xy"]
    msgs.append(dict(tipo="posicion", trip="P3", t=ms, pos=[float(p3[0]), float(p3[1]), 0.0], marco="piso",
                     fuente="video", incert_m=0.3, postura="sentado" if t <= 0 else "de pie"))
    if t < 0:
        msgs.append(dict(tipo="medicion", trip="P1", t=ms, sensor="pulso", valor=74, unidad="lpm", calidad=0.95))
    if abs(t) < PASO_S / 2:
        msgs.append(dict(tipo="evento", trip="P1", t=ms, evento="perdida_pulso", calidad=0.9))
    if p4_pos is not None:   # solo en el primer paso: la posición vieja de P4, con su hora de hace 180 s
        msgs.append(dict(tipo="posicion", trip="P4", t=int((AHORA - 180) * 1000), pos=list(p4_pos), marco="piso",
                         fuente="video", incert_m=0.5, postura="de pie"))
    return msgs


AHORA = 1000.0
T0 = -3.0


def _p4_pos(v):
    """P4 quedó vista por última vez en la planta 1 (el escenario no da más): el centro libre de esa planta."""
    gr = v["grillas"][1]
    iy, ix = np.nonzero(gr["libre"])
    cx, cy = gr["g"].centro(ix, iy)
    return (float(np.median(cx)), float(np.median(cy)), float(v["plantas"][1]["z_piso"]))


def _en_zona(xy, z):
    """Punto dentro del rectángulo de la zona (esquinas en orden)."""
    e = np.asarray(z["esquinas"], float)
    x, y = xy
    dentro = False
    for i in range(len(e)):
        (x1, y1), (x2, y2) = e[i], e[(i + 1) % len(e)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            dentro = not dentro
    return dentro


def pieza_de(gr, nombres, xy, _cache={}):
    """Pieza del punto; bajo un mueble (la cama) la grilla no tiene etiqueta y vale la de la celda etiquetada más
    cercana."""
    from orquestador import demo
    p = demo._pieza_en(gr, nombres, xy)
    if p is not None:
        return p
    clave = id(gr)
    if clave not in _cache:
        iy, ix = np.nonzero(gr["reg"] > 0)
        _cache[clave] = (iy, ix, *gr["g"].centro(ix, iy))
    iy, ix, cx, cy = _cache[clave]
    k = int(np.argmin((cx - xy[0]) ** 2 + (cy - xy[1]) ** 2))
    return nombres.get(gr["regs"][int(gr["reg"][iy[k], ix[k]]) - 1])


def filtrar_piezas(serie, minimo):
    """[(t, pieza)] → misma serie, pero un cambio de pieza solo cuenta si dura ≥ `minimo` muestras (las puertas)."""
    out, actual = [], None
    for k, (t, p) in enumerate(serie):
        if p != actual and p is not None:
            if all(q == p for _, q in serie[k:k + minimo]) or actual is None:
                actual = p
        out.append((t, actual))
    return out


def simular(esc, v, tl, sim, t_fin):
    """Corre el Monitor real con los mensajes de la simulación. Devuelve (cuadros por segundo, eventos)."""
    from orquestador import demo
    from personas import Monitor
    gr = v["grillas"][0]
    nombres = {p["region"]: p["nombre"] for p in v["piezas"]}
    z3 = next(z for z in v["zonas"] if z["id"] == "z3")
    m = Monitor()
    p4 = _p4_pos(v)
    eventos = [dict(t=-180.0, quien="P4", texto="última posición de P4 (planta 1); después la cámara no la vuelve a ver")]
    ts = np.round(np.arange(T0, t_fin + 1e-9, PASO_S), 2)
    crudo = {"P1": [], "P2": [], "P3": []}
    estados = []
    sim._rumbo = None
    for t in ts:
        est = sim.estado(max(float(t), 0.0))
        for msg in _mensajes(float(t), sim, est, p4 if t == ts[0] else None):
            for ev in m.procesar(msg, ahora=AHORA + float(t)):
                if ev["tipo"] == "sospecha_paro":
                    eventos.append(dict(t=float(t), quien="P1", texto="reloj de P1: pérdida de pulso → el Monitor "
                                        "pasa a P1 a «sospecha de paro»"))
        if abs(t - round(t)) < 1e-6:
            for ev in m.revisar(AHORA + float(t)):
                if ev["tipo"] == "sin_datos":
                    eventos.append(dict(t=float(t), quien=ev["trip"], texto=f"el sensor de {ev['sensor']} de "
                                        f"{ev['trip']} calla {ev['segundos']:.0f} s → nivel «sin dato» (la sospecha "
                                        "de paro se mantiene: solo una persona la levanta)"))
        for p in crudo:
            g = m.gemelos[p]
            crudo[p].append((float(t), pieza_de(gr, nombres, g.pos[:2])))
        estados.append((float(t), est, {p: g.resumen() for p, g in m.gemelos.items()}))
    filtradas = {p: dict(filtrar_piezas(s, int(PERMANENCIA_S / PASO_S))) for p, s in crudo.items()}

    cuadros, previo = [], None
    roles = esc["plan"]["roles"]
    for t, est, gem in estados:
        p1z = est["p1_pose"][2, 3] - sim.z0
        if p1z > 0.45:
            p1_rel = ("sobre", "o161", "sobre la cama")
        elif _en_zona(est["p1_xy"], z3) and est["bajado"]:
            p1_rel = ("en", "z3", "en el piso, en la zona RCP z3")
        else:
            p1_rel = ("en", "o161", "la bajan al piso entre dos")
        d3, accion3 = sim.p3(max(t, 0.0))
        if t < sim.parada / 1.2 + 1.5:
            dea = ("en", "p:pieza 1", "en pieza 1, colgado en la pared")
        elif accion3 == "llegó":
            dea = ("junto a", "P1", "junto a P1, en el dormitorio 1")
        else:
            dea = ("lo lleva", "P3", "lo lleva P3")
        personas = {}
        for p in ("P1", "P2", "P3", "P4"):
            g = gem[p]
            edad = AHORA + t - g["t_pos"] if g["t_pos"] is not None else None
            pieza = filtradas[p][t] if p in filtradas else None
            personas[p] = dict(pieza=pieza, planta=1 if p == "P4" else 0, postura=g["postura"], estado=g["estado"],
                               edad_s=round(edad, 1) if edad is not None else None,
                               vieja=edad is not None and edad > 60)
        rol = {}
        if t >= 0:
            rol[roles["comprime"]] = "comprime" + (" (comprimiendo)" if est["p2_llego"] else " (en camino)")
            rol[roles["trae_dea"]] = "trae el DEA" + (" (llegó)" if accion3 == "llegó" else " (en camino)")
        orq = ("esperando" if t < 0 else "leyendo la foto de t = 0" if t < tl["lectura_s"] else
               "pensando sobre la foto de t = 0" if t < tl["t_llm"] else "respondió (la revisa el código)")
        c = dict(t=round(t, 1), personas=personas, p1=p1_rel, dea=dea, roles=rol, orquestador=orq)
        if previo is not None:
            eventos += _cambios(previo, c)
        previo = c
        if abs(t - round(t)) < 1e-6:
            cuadros.append(c)
    if t_fin >= 0:
        eventos.append(dict(t=0.0, quien="protocolo", texto=f"el protocolo fijo (código, ms) reparte roles: comprime "
                            f"{roles['comprime']}, trae el DEA {roles['trae_dea']}; P4 sin rol (posición vieja); "
                            "salen los avisos automáticos"))
        eventos.append(dict(t=0.0, quien="orquestador", texto="el orquestador recibe una FOTO del grafo: memoria "
                            "(capa fija) + hechos de t = 0 (capa viva)"))
        eventos.append(dict(t=float(tl["t_llm"]), quien="orquestador", texto="llega la decisión del Qwen, pensada "
                            "sobre la foto de t = 0; la revisa el código"))
    eventos.sort(key=lambda e: (e["t"], e["quien"]))
    return cuadros, eventos


def _cambios(a, b):
    t = b["t"]
    out = []
    for p in ("P1", "P2", "P3"):
        pa, pb = a["personas"][p], b["personas"][p]
        if pa["pieza"] != pb["pieza"] and pb["pieza"]:
            out.append(dict(t=t, quien=p, texto=f"{p} pasa de {pa['pieza']} a {pb['pieza']} (arista «en» cambia)"))
        if pa["postura"] != pb["postura"] and t > 0:
            out.append(dict(t=t, quien=p, texto=f"{p}: postura {pa['postura']} → {pb['postura']}"))
    if a["p1"][2] != b["p1"][2]:
        out.append(dict(t=t, quien="P1", texto=f"P1: {a['p1'][2]} → {b['p1'][2]}"))
    if a["dea"][2] != b["dea"][2]:
        out.append(dict(t=t, quien="DEA", texto=f"DEA: {a['dea'][2]} → {b['dea'][2]}"))
    for p, r in b["roles"].items():
        if a["roles"].get(p) and a["roles"][p] != r:
            out.append(dict(t=t, quien=p, texto=f"{p}: {a['roles'][p]} → {r}"))
    if a["orquestador"] != b["orquestador"] and b["orquestador"].startswith("pensando"):
        out.append(dict(t=t, quien="orquestador", texto="el Qwen terminó de leer el prompt y empieza a pensar"))
    return out


# ---------------------------------------------------------------- lo que lee el orquestador

def hechos_en(c):
    """La capa viva de un cuadro, en texto, con el estilo de demo.hechos (código, no LLM)."""
    P = c["personas"]
    estado1 = {"sospecha_paro": "sospecha de paro"}.get(P["P1"]["estado"], P["P1"]["estado"])
    lineas = [f"t = {c['t']:.0f} s. P1: {estado1}, {c['p1'][2]}, en la pieza {P['P1']['pieza']}."]
    for p in ("P2", "P3"):
        x = P[p]
        rol = c["roles"].get(p)
        lineas.append(f"{p}: en {x['pieza']}, posición de hace {x['edad_s']:.0f} s, {x['postura']}"
                      + (f"; rol: {rol}" if rol else "") + ".")
    lineas.append(f"P4: última posición de hace {P['P4']['edad_s']:.0f} s, en la planta 1. Posición vieja: sin rol.")
    lineas.append(f"DEA: {c['dea'][2]}.")
    return "\n".join(lineas)


def diferencias(c0, c):
    """Lo que cambió en la capa viva entre dos cuadros, en frases cortas."""
    out = []
    for p in ("P1", "P2", "P3"):
        a, b = c0["personas"][p], c["personas"][p]
        if a["pieza"] != b["pieza"]:
            out.append(f"{p}: {a['pieza']} → {b['pieza']}")
        if a["postura"] != b["postura"]:
            out.append(f"{p}: {a['postura']} → {b['postura']}")
    if c0["p1"][2] != c["p1"][2]:
        out.append(f"P1: {c0['p1'][2]} → {c['p1'][2]}")
    if c0["dea"][2] != c["dea"][2]:
        out.append(f"DEA: {c0['dea'][2]} → {c['dea'][2]}")
    for p, r in c["roles"].items():
        if c0["roles"].get(p) != r:
            out.append(f"{p}: {c0['roles'].get(p, 'sin rol')} → {r}")
    if c0["personas"]["P4"]["edad_s"] != c["personas"]["P4"]["edad_s"]:
        out.append(f"P4: su última posición ya tiene {c['personas']['P4']['edad_s']:.0f} s")
    return out


def lectura(esc, r):
    """Cómo se compone lo que lee el Qwen. Los tokens por parte son estimados por proporción de caracteres sobre el
    total medido en Kaggle (tokens_prompt)."""
    from orquestador import demo
    prompt = (demo.SALIDA / "prompt.txt").read_text(encoding="utf-8")
    partes = {"instrucciones del rol": len(demo.SISTEMA), "memoria del grafo (capa fija)": len(esc["memoria"]),
              "hechos del momento (capa viva)": len(esc["hechos"])}
    partes["formato y marcas"] = len(prompt) - sum(partes.values())
    total_tok = r.get("tokens_prompt") or 0
    return [dict(parte=k, caracteres=v, tokens_aprox=round(total_tok * v / len(prompt))) for k, v in partes.items()]


# ---------------------------------------------------------------- disposición del dibujo

def disposicion(v):
    """Posiciones fijas (en un lienzo de 1000 × 640) de los nodos de la capa fija que se dibujan."""
    nodo = {n["id"]: n for n in v["arbol"]["nodos"]}
    pos = {"casa": (470, 40), "planta0": (330, 125), "planta1": (880, 125)}
    for i, p in enumerate(ORDEN_PIEZAS):
        pos[f"p:{p}"] = (60 + i * 140, 235)
    pos["a:dormitorio 1:1"] = (690, 335)
    pos["o161"] = (690, 425)
    pos["z3"] = (870, 335)
    otras0 = sum(1 for n in v["arbol"]["nodos"] if n["tipo"] == "pieza" and n["planta"] == 0) - len(ORDEN_PIEZAS)
    otras1 = sum(1 for n in v["arbol"]["nodos"] if n["tipo"] == "pieza" and n["planta"] == 1)
    etiquetas = {"casa": "casa 00861", "planta0": "planta 0", "planta1": f"planta 1 ({otras1} piezas)",
                 "a:dormitorio 1:1": nodo["a:dormitorio 1:1"]["etiqueta"], "o161": "cama o161",
                 "z3": "zona RCP z3"}
    for p in ORDEN_PIEZAS:
        etiquetas[f"p:{p}"] = p
    pos["otras0"] = (120, 150)
    etiquetas["otras0"] = f"+{otras0} piezas"
    aristas = [("casa", "planta0", "en"), ("casa", "planta1", "en"), ("planta0", "otras0", "en"),
               ("a:dormitorio 1:1", "p:dormitorio 1", "en"), ("o161", "a:dormitorio 1:1", "en"),
               ("z3", "p:dormitorio 1", "en"), ("z3", "a:dormitorio 1:1", "junto a")]
    aristas += [(f"p:{p}", "planta0", "en") for p in ORDEN_PIEZAS]
    aristas += [(f"p:{a}", f"p:{b}", "conecta_con") for a, b in zip(ORDEN_PIEZAS, ORDEN_PIEZAS[1:])]
    return pos, etiquetas, aristas


def posiciones_vivas(c, pos):
    """Dónde va cada nodo vivo (personas y DEA) en el lienzo, según su arista actual."""
    out = {}
    ancla1 = pos["z3"] if c["p1"][1] == "z3" else pos["o161"]
    out["P1"] = (ancla1[0], ancla1[1] + 95 if c["p1"][1] == "z3" else ancla1[1] + 85)
    for p, dx, y in (("P2", -30, 330), ("P3", 30, 395)):
        pieza = c["personas"][p]["pieza"]
        if pieza == "dormitorio 1":
            out[p] = (out["P1"][0] + (-150 if p == "P2" else -15), 600)
        else:
            out[p] = (pos.get(f"p:{pieza}", pos["p:living 1"])[0] + dx, y)
    out["P4"] = (950, 200)
    rel, a, _ = c["dea"]
    if rel == "en":
        out["DEA"] = (pos["p:pieza 1"][0], 425)
    elif rel == "lo lleva":
        out["DEA"] = (out["P3"][0] + 35, out["P3"][1] + 48)
    else:
        out["DEA"] = (min(out["P1"][0] + 105, 965), out["P1"][1] + 45)
    return out


# ---------------------------------------------------------------- salidas

def datos():
    from orquestador import demo, video_demo as vd
    esc, v, resp = vd.cargar()
    r = resp["pensar"]
    checks, _ = demo.validar(esc, r["respuesta"], v["arbol"])
    tl = vd.linea_de_tiempo(esc, r, checks)
    sim = vd.Simulacion(esc, v, tl)
    t_fin = math.ceil(tl["t_llm"]) + 5
    cuadros, eventos = simular(esc, v, tl, sim, t_fin)
    c0 = next(c for c in cuadros if c["t"] == 0)
    for c in cuadros:
        c["hechos_ahora"] = hechos_en(c) if c["t"] >= 0 else ""
        c["cambio_desde_lectura"] = diferencias(c0, c) if c["t"] >= 0 else []
    pos, etiquetas, aristas = disposicion(v)
    for c in cuadros:
        c["xy"] = {k: [round(a, 1), round(b, 1)] for k, (a, b) in posiciones_vivas(c, pos).items()}
    memoria = esc["memoria"].splitlines()
    rel = [i for i, l in enumerate(memoria) if any(p in l for p in ORDEN_PIEZAS) or "Planta" in l
           or l.startswith("Casa")]
    return dict(t_llm=tl["t_llm"], lectura_s=tl["lectura_s"], t_comp=tl["t_comp"], t_dea=tl["t_dea"],
                pos={k: list(p) for k, p in pos.items()}, etiquetas=etiquetas, aristas=aristas, cuadros=cuadros,
                eventos=eventos, memoria=memoria, memoria_relevante=rel, hechos_leidos=esc["hechos"],
                lectura=lectura(esc, r), tokens_cache_sin_pensar=resp.get("sin_pensar", {}).get("tokens_cache"))


def figuras(d, carpeta, instantes=(0, 20, 27, None)):
    """Cuatro fotos del grafo en negro (estilo del informe) y la composición de lo que lee el orquestador."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    carpeta.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "serif", "font.size": 9})
    ts = [t if t is not None else math.ceil(d["t_llm"]) for t in instantes]
    fig, ejes = plt.subplots(2, 2, figsize=(10.5, 7.2))
    for ax, t in zip(ejes.flat, ts):
        c = next(c for c in d["cuadros"] if c["t"] == t)
        P = d["pos"]
        for a, b, rel in d["aristas"]:
            (x1, y1), (x2, y2) = P[a], P[b]
            ax.plot([x1, x2], [y1, y2], color="0.55" if rel == "en" else "black",
                    ls="-" if rel != "junto a" else ":", lw=0.8 if rel == "en" else 1.6, zorder=1)
        for k, (x, y) in P.items():
            ax.text(x, y, d["etiquetas"][k], ha="center", va="center", fontsize=7.5, zorder=3,
                    bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="0.3", lw=0.6))
        xy = c["xy"]
        vivos = []
        for p in ("P1", "P2", "P3"):
            pieza = c["personas"][p]["pieza"]
            ancla = (P["z3"] if c["p1"][1] == "z3" else P["o161"]) if p == "P1" else P[f"p:{pieza}"]
            vivos.append((p, ancla, "-"))
        vivos.append(("P4", P["planta1"], "--"))
        dea_ancla = {"en": P["p:pieza 1"], "lo lleva": xy["P3"], "junto a": xy["P1"]}[c["dea"][0]]
        vivos.append(("DEA", dea_ancla, "-"))
        for k, ancla, ls in vivos:
            x, y = xy[k]
            ax.plot([x, ancla[0]], [y, ancla[1]], color="black", ls=ls, lw=1.3, zorder=2)
            txt = k
            if k in c["personas"]:
                pp = c["personas"][k]
                if k == "P1":
                    txt += "\n" + ("sospecha paro" if pp["estado"] == "sospecha_paro" else pp["estado"])
                elif k == "P4":
                    txt += f"\nhace {pp['edad_s']:.0f} s"
                else:
                    txt += "\n" + (c["roles"].get(k, "").split(" (")[0] or pp["postura"])
            ax.text(x, y, txt, ha="center", va="center", fontsize=7.5, zorder=4, color="white" if k != "P4" else "black",
                    bbox=dict(boxstyle="round,pad=0.3", fc="black" if k != "P4" else "white", ec="black",
                              lw=0.8, ls="--" if k == "P4" else "-"))
        ax.set_xlim(0, 1000)
        ax.set_ylim(640, 0)
        ax.axis("off")
        titulo = {0: "t = 0 s: alerta; el orquestador lee esta foto",
                  20: "t = 20 s: P2 comprime, P3 llega con el DEA",
                  27: "t = 27 s: P1 ya está en el piso (zona z3)"}.get(t, f"t = {t} s: el Qwen responde sobre la foto de t = 0")
        ax.set_title(titulo, fontsize=9.5)
    fig.tight_layout()
    fig.savefig(carpeta / "grafo_vivo_fotos.png", dpi=200)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 2.1))
    x = 0
    grises = ["0.85", "0.45", "black", "0.7"]
    # rótulo de cada parte: (y, alineación, x relativo) para que los tramos cortos no se pisen
    sitio = [(0.62, "left", 0.0), (0.0, "center", 0.5), (0.62, "center", 0.5), (-0.62, "right", 1.0)]
    for k, (p, g) in enumerate(zip(d["lectura"], grises)):
        w = p["tokens_aprox"]
        ax.barh(0, w, left=x, height=0.6, color=g, edgecolor="black", lw=0.6)
        y, ha, fx = sitio[k]
        txt = f"{p['parte']}: ≈ {p['tokens_aprox']:,} tokens".replace(",", ".")
        ax.text(x + w * fx, y, txt, ha=ha, va="center", fontsize=8.5, color="white" if k == 1 else "black")
        x += w
    ax.set_xlim(0, x)
    ax.set_ylim(-1, 1)
    ax.set_yticks([])
    ax.set_xlabel("tokens del prompt (total medido en Kaggle; reparto por proporción de caracteres)")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(carpeta / "grafo_vivo_lectura.png", dpi=200)
    plt.close(fig)


def pagina(d, archivo):
    plantilla = (RAIZ / "orquestador" / "grafo_vivo.html").read_text(encoding="utf-8")
    archivo.write_text(plantilla.replace("/*@@DATOS@@*/null", json.dumps(d, ensure_ascii=False)), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from orquestador import demo
    d = datos()
    salida = demo.SALIDA
    (salida / "grafo_vivo.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    pagina(d, salida / "grafo_vivo.html")
    figuras(d, salida / "figuras")
    print(len(d["cuadros"]), "cuadros,", len(d["eventos"]), "eventos ->", salida / "grafo_vivo.html")
    for e in d["eventos"][:40]:
        print(f"  {e['t']:7.1f} s  {e['quien']:11s} {e['texto']}")


if __name__ == "__main__":
    main()
