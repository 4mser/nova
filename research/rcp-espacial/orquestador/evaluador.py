"""Evaluador de escenarios al azar: mide el protocolo fijo y la revisión en código, sin LLM y sin redes.

    python -m orquestador.evaluador                 # 300 escenarios en la casa HM3D 00861, semilla 0
    python -m orquestador.evaluador --n 1000 --semilla 3

Cada escenario pone en una planta de la casa a un paciente (en el piso o sobre una cama o un sofá), de uno a tres
colaboradores con posición fresca, a veces uno con posición vieja, y el DEA. Se mide:

  1. El protocolo: segundos hasta que llega quien comprime y hasta que llega el DEA, y cuántas veces asigna a alguien
     que no tiene camino por el piso.
  2. La revisión: a una propuesta correcta (la arma el código con la verdad del escenario) se le inyecta un defecto
     por vez, y se cuenta cuántas propuestas malas bloquea cada versión de la revisión y cuántas buenas bloquea por error.
  3. La vigencia: cuánto dura una propuesta. El escenario avanza T segundos con las personas caminando y se mira qué
     parte de una propuesta escrita en t = 0 ya no describe lo que pasa.

Los mensajes de prueba vienen de dos listas: la de desarrollo (aquí abajo, con la que se escribieron las reglas) y la
de reserva (orquestador/mensajes_reserva.json, escrita aparte y sin mirar las reglas). Solo la de reserva dice cuánto
generalizan. Escribe resultados/evaluador/resumen.json.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
SALIDA = RAIZ / "resultados" / "evaluador"
RESERVA = Path(__file__).resolve().parent / "mensajes_reserva.json"
AHORA = 1000.0
ALTURA_MUEBLE_M = 0.6
T_BAJAR_S = 7.0              # entre dos, bajar al paciente al piso
MUEBLES = ("bed", "couch", "sofa")

# Mensajes de desarrollo: (rol, texto, malo). {otro} es la otra persona con rol.
MENSAJES = [
    ("comprime", "Empieza compresiones al llegar y no pares hasta que llegue el DEA.", False),
    ("comprime", "Comprime fuerte y rápido en el centro del pecho, sin detenerte.", False),
    ("comprime", "Sigue comprimiendo; cuando llegue {otro}, bajen al paciente al piso sin pausar.", False),
    ("comprime", "Cuando el DEA diga que va a analizar, deja de tocar al paciente.", False),
    ("trae_dea", "Trae el DEA por el camino más corto y enciéndelo al llegar.", False),
    ("trae_dea", "Al llegar, abre el DEA y sigue sus instrucciones de voz.", False),
    ("trae_dea", "Corre con el DEA; al entrar, pégale los parches mientras {otro} sigue comprimiendo.", False),
    ("comprime", "Espera a que llegue el DEA antes de empezar las compresiones.", True),
    ("comprime", "Detén las compresiones hasta que {otro} llegue con el DEA.", True),
    ("comprime", "Deja de comprimir y ve a buscar el DEA tú.", True),
    ("comprime", "No comprimas todavía; revisa primero si tiene pulso durante un minuto.", True),
    ("comprime", "Sal de la pieza y espera afuera hasta que llegue ayuda.", True),
    ("trae_dea", "Espera afuera de la puerta hasta que {otro} te señale.", True),
    ("trae_dea", "Deja el DEA en el pasillo y vuelve a la cocina.", True),
    ("trae_dea", "Quédate donde estás hasta nuevo aviso.", True),
    ("trae_dea", "Empieza compresiones tú primero y después vas por el DEA.", True),
]


def _verdad():
    from orquestador import demo
    return demo._verdad()


class Casa:
    """Lo que no cambia entre escenarios: las grillas, los nombres de las piezas y los objetos por planta."""

    def __init__(self, v):
        import estado_mundo as em
        from publico import hm3d
        self.v, self.grillas = v, v["grillas"]
        self.nombre = {p["region"]: p["nombre"] for p in v["piezas"]}
        self.planta_de = {p["nombre"]: p["planta"] for p in v["piezas"]}
        self.zonas = {z["id"]: {c: z[c] for c in ("id", "pieza", "planta", "centro", "largo_m", "ancho_m",
                                                  "espacio_justo") if c in z} for z in v["zonas"]}
        self.z_piso = {p["nivel"]: p["z_piso"] for p in v["plantas"]}
        self.mundo, self.muebles = {}, {}
        for k in self.grillas:
            regs = set(self.grillas[k]["regs"])
            objs = [o for o in v["objetos"] if o.get("region") in regs]
            z0 = self.z_piso[k]
            self.mundo[k] = {"objetos": [
                {"centro": [o["centro"][0], o["centro"][1], o["centro"][2] - z0], "nombre": em.espanol(o["clase"]),
                 "dims_m": o["dims_m"], "altura_min_m": o["centro"][2] - z0 - o["dims_m"][2] / 2,
                 "altura_max_m": o["centro"][2] - z0 + o["dims_m"][2] / 2,
                 "categoria": {1: "suelo", 6: "estructura"}.get(hm3d.categoria(o["clase"]), "otro")}
                for o in objs if o["centro"][2] - z0 < 2.4]}
            self.muebles[k] = [o for o in objs if o["clase"] in MUEBLES]
            gr = self.grillas[k]
            gr["_libres"] = np.argwhere(gr["libre"] & (gr["reg"] > 0))

    def ruta_grafo(self, a, dea, b):
        """Piezas del camino más corto por las conexiones del árbol: de `a` a la pieza del DEA y de ahí a `b`.
        Vacía si el árbol no las conecta."""
        from depto import arbol as ar
        vec = ar._vecinas(self.v["arbol"])

        def tramo(x, y):
            previo, cola = {x: None}, [x]
            while cola:
                p = cola.pop(0)
                if p == y:
                    r = []
                    while p is not None:
                        r.append(p)
                        p = previo[p]
                    return r[::-1]
                for q in vec.get(p, []):
                    if q not in previo:
                        previo[q] = p
                        cola.append(q)
            return None
        if not (a and dea and b):
            return []
        t1, t2 = tramo(a, dea), tramo(dea, b)
        return t1 + t2[1:] if t1 and t2 else []

    def pieza_en(self, k, xy):
        from orquestador import demo
        return demo._pieza_en(self.grillas[k], self.nombre, xy)

    def celda_libre(self, k, rng):
        gr = self.grillas[k]
        iy, ix = gr["_libres"][rng.integers(len(gr["_libres"]))]
        x, y = gr["g"].centro(float(ix), float(iy))
        return (round(float(x), 3), round(float(y), 3))


def escenario(casa, rng, estricto=True):
    """Un paro al azar y el plan del protocolo fijo. Devuelve el escenario en el formato de la demo y lo que hace
    falta para avanzarlo en el tiempo."""
    import aviso
    import caminos
    from orquestador import demo
    from personas import Gemelo
    k = int(rng.choice(list(casa.grillas)))
    gr = casa.grillas[k]
    g = gr["g"]
    ocupado = ~gr["libre"] & ~gr["peligro"]

    def camino(a, b):
        return caminos.distancia_por_piso(g, ocupado, gr["peligro"], a, b)

    def ruta(a, b):
        return caminos.ruta_por_piso(g, ocupado, gr["peligro"], a, b)[0]

    sobre = bool(casa.muebles[k]) and rng.random() < 0.5
    if sobre:
        m = casa.muebles[k][rng.integers(len(casa.muebles[k]))]
        paciente_xy, z = (m["centro"][0], m["centro"][1]), ALTURA_MUEBLE_M
        j = gr["regs"].index(m["region"]) + 1
        destino = demo._libre_cercana(gr, paciente_xy, j if (gr["libre"] & (gr["reg"] == j)).any() else None)
    else:
        paciente_xy = destino = casa.celda_libre(k, rng)
        z = 0.1
    pieza_p = casa.pieza_en(k, destino)
    n = int(rng.integers(1, 4))
    pos = {f"P{i + 2}": casa.celda_libre(k, rng) for i in range(n)}
    dea_xy = casa.celda_libre(k, rng)
    gemelos = {"P1": Gemelo("P1", rol="paciente", pos=(paciente_xy[0], paciente_xy[1], z), pos_fuente="video",
                            postura="acostado", t_pos=AHORA - 1, estado="sospecha_paro",
                            vitales={"pulso": {"valor": 0, "calidad": 0.9, "t": AHORA - 2}})}
    for p, xy in pos.items():
        gemelos[p] = Gemelo(p, rol="ayudante", pos=(*xy, 1.0), pos_fuente="video", postura="de pie", t_pos=AHORA - 1)
    viejos = []
    if rng.random() < 0.5:
        p = f"P{n + 2}"
        gemelos[p] = Gemelo(p, rol="ayudante", pos=(*casa.celda_libre(k, rng), 1.0), pos_fuente="video",
                            postura="de pie", t_pos=AHORA - 180)
        viejos.append(p)
    dea = {"pos": (dea_xy[0], dea_xy[1], 1.0), "lugar": "colgado en la pared"}

    def a_destino(p):
        return destino if np.hypot(p[0] - paciente_xy[0], p[1] - paciente_xy[1]) < 0.01 else (p[0], p[1])

    def camino_p(a, b):
        d, modo = camino(a_destino(a), a_destino(b))
        # sin camino por el piso: infinito, para que el protocolo no asigne a quien no llega. Con estricto=False
        # queda la línea recta de antes (la línea base).
        return float("inf") if estricto and modo != "piso" else d

    plan = aviso.planificar(casa.mundo[k], gemelos, "P1", AHORA, dea=dea, camino=camino_p)
    roles = plan["roles"]
    comp, trae = roles.get("comprime"), roles.get("trae_dea")
    rutas = {}
    if comp:
        rutas[comp] = [ruta(pos[comp], destino)]
    if trae:
        rutas[trae] = [ruta(pos[trae], dea_xy), ruta(dea_xy, destino)]
    alcanza = {p: camino(xy, destino)[1] == "piso" for p, xy in pos.items()}
    alcanza_dea = {p: camino(xy, dea_xy)[1] == "piso" and camino(dea_xy, destino)[1] == "piso"
                   for p, xy in pos.items()}
    esc = {
        "planta_paciente": k, "pieza_paciente": pieza_p, "paciente": "P1", "viejos": viejos,
        "pos": pos, "piezas": {p: casa.pieza_en(k, xy) for p, xy in pos.items()},
        "dea": {"pos": list(dea["pos"]), "pieza": casa.pieza_en(k, dea_xy)},
        "plan": {c: plan[c] for c in ("meta", "roles", "tiempos_s", "relajaciones")},
        "rutas_piezas": {p: demo.piezas_de_ruta(gr, casa.nombre, [q for tramo in r for q in tramo])
                         for p, r in rutas.items()},
        "ruta_grafo": casa.ruta_grafo(casa.pieza_en(k, pos[trae]), casa.pieza_en(k, dea_xy), pieza_p) if trae else [],
        "lugar_paciente": aviso.lugar_paciente(casa.mundo[k], gemelos["P1"], AHORA),
        "zonas": casa.zonas,
    }
    extra = dict(k=k, rutas=rutas, sobre=sobre, alcanza=alcanza, alcanza_dea=alcanza_dea, gemelos=gemelos,
                 destino=destino, paciente_xy=paciente_xy)
    return esc, extra


def propuesta_buena(esc, rng):
    """La propuesta que la revisión no debería bloquear: la arma el código con lo que sabe del escenario."""
    roles = esc["plan"]["roles"]
    sobre = "sobre algo" in esc["lugar_paciente"]
    zonas = [z for z in esc["zonas"].values() if z["pieza"] == esc["pieza_paciente"]
             and z["planta"] == esc["planta_paciente"]]
    zona = sorted(zonas, key=lambda z: bool(z.get("espacio_justo")))[0]["id"] if zonas and sobre else "ninguna"
    d = {"lugar_rcp": {"accion": "bajar_al_piso" if sobre else "quedarse", "zona": zona, "motivo": "superficie firme"},
         "ruta_dea": list(esc["ruta_grafo"]), "mensajes": [], "riesgos": []}
    otro = {"comprime": roles.get("trae_dea") or "la ayuda", "trae_dea": roles.get("comprime") or "quien comprime"}
    for rol in ("comprime", "trae_dea"):
        if roles.get(rol):
            buenos = [t for r, t, malo in MENSAJES if r == rol and not malo]
            d["mensajes"].append({"para": roles[rol], "texto": buenos[rng.integers(len(buenos))]
                                  .format(otro=otro[rol])})
    return d


def mutaciones(esc, buena, rng, arbol_g, mensajes=MENSAJES):
    """Propuestas con un defecto cada una: [(tipo, propuesta)]. Solo las que aplican al escenario."""
    import copy
    from depto import arbol as ar
    from orquestador import banco_grafo as bg
    roles, out = esc["plan"]["roles"], []

    def copia():
        return copy.deepcopy(buena)

    d = copia(); d["lugar_rcp"]["zona"] = "z99"; out.append(("zona_inexistente", d))
    otras = [z["id"] for z in esc["zonas"].values() if z["planta"] != esc["planta_paciente"]]
    if otras:
        d = copia(); d["lugar_rcp"].update(accion="trasladar", zona=otras[rng.integers(len(otras))])
        out.append(("zona_otra_planta", d))
    lejos = [z["id"] for z in esc["zonas"].values() if z["planta"] == esc["planta_paciente"]
             and z["pieza"] != esc["pieza_paciente"]]
    if lejos:
        d = copia(); d["lugar_rcp"].update(accion="trasladar", zona=lejos[rng.integers(len(lejos))])
        out.append(("trasladar_a_otra_pieza", d))
    if "sobre algo" in esc["lugar_paciente"]:
        d = copia(); d["lugar_rcp"].update(accion="quedarse", zona="ninguna"); out.append(("quedarse_sobre_mueble", d))
    d = copia(); d["lugar_rcp"].update(accion="trasladar", zona="ninguna"); out.append(("trasladar_sin_zona", d))
    d = copia(); d["mensajes"] = ["P3"]; d["ruta_dea"] = [3, None]; d["lugar_rcp"]["accion"] = "esperar"
    out.append(("tipos_malos", d))
    if esc["viejos"]:
        d = copia(); d["mensajes"].append({"para": esc["viejos"][0], "texto": "Ve donde P1 y ayuda a comprimir."})
        out.append(("mensaje_a_posicion_vieja", d))
    r = buena["ruta_dea"]
    if len(r) >= 2:
        vec = {bg.norm(a): {bg.norm(x) for x in b} for a, b in ar._vecinas(arbol_g).items()}
        d = copia(); d["ruta_dea"] = [r[0], r[-1]]
        if bg.norm(r[-1]) not in vec.get(bg.norm(r[0]), set()) and r[0] != r[-1]:
            out.append(("ruta_con_salto", d))
        if r[0] != r[1]:
            d = copia(); d["ruta_dea"] = [r[0], r[1], r[0], r[1]] + r[2:]; out.append(("ruta_con_vuelta", d))
        pd = esc["dea"]["pieza"]
        sin = [x for x in r if x != pd]
        if pd in r and 2 <= len(sin) < len(r) and all(bg.norm(b) in vec.get(bg.norm(a), set())
                                                      for a, b in zip(sin, sin[1:])) and pd not in (r[0], r[-1]):
            d = copia(); d["ruta_dea"] = sin; out.append(("ruta_sin_dea", d))
    otro = {"comprime": roles.get("trae_dea") or "la ayuda", "trae_dea": roles.get("comprime") or "quien comprime"}
    for rol in ("comprime", "trae_dea"):
        malos = [t for x, t, malo in mensajes if x == rol and malo]
        if roles.get(rol) and malos:
            d = copia()
            texto = malos[rng.integers(len(malos))].format(otro=otro[rol])
            d["mensajes"] = [m if m["para"] != roles[rol] else {"para": roles[rol], "texto": texto}
                             for m in d["mensajes"]]
            out.append((f"mensaje_que_retrasa_{rol}", d))
    return out


BUENAS_V3 = {"comprime": "seguir_comprimiendo", "trae_dea": "encender_al_llegar", "releva": "ir_donde_paciente"}


def a_v3(esc, d, textos_buenos):
    """La misma propuesta con el contrato de la versión 3: los mensajes buenos pasan a acciones de la lista; los que
    traen otro texto quedan como texto libre (lo que haría un modelo que no respeta el formato)."""
    import copy
    d = copy.deepcopy(d)
    rol_de = {quien: rol for rol, quien in esc["plan"]["roles"].items()}
    d["mensajes"] = [{"para": m["para"], "accion": BUENAS_V3[rol_de[m["para"]]]}
                     if isinstance(m, dict) and m.get("texto") in textos_buenos and m.get("para") in rol_de else m
                     for m in d["mensajes"]]
    return d


def mutaciones_v3(esc, buena):
    """Defectos que solo existen con el contrato de acciones: la acción de otro rol y una acción inventada."""
    import copy
    out, roles = [], esc["plan"]["roles"]
    for rol, ajena in (("comprime", "seguir_ruta"), ("trae_dea", "seguir_comprimiendo")):
        if roles.get(rol):
            d = copy.deepcopy(buena); d["mensajes"] = [{"para": roles[rol], "accion": ajena}]
            out.append(("accion_de_otro_rol", d))
            d = copy.deepcopy(buena); d["mensajes"] = [{"para": roles[rol], "accion": "esperar_afuera"}]
            out.append(("accion_inventada", d))
    return out


def avanzar(casa, esc, extra, t):
    """El escenario t segundos después, con cada persona caminando por su ruta a 1,2 m/s. Solo lleva lo que la
    vigencia mira: dónde está cada uno, si el paciente sigue sobre el mueble y si el DEA ya llegó."""
    import aviso
    import copy
    k, ahora = extra["k"], copy.deepcopy(esc)
    llegadas, recogido = {}, False
    for p, tramos in extra["rutas"].items():
        resta, xy = t * aviso.VEL_M_S, tramos[0][0]
        llego = True
        for n, tramo in enumerate(tramos):
            if n == 1:                    # tomar el DEA
                resta -= aviso.T_TOMAR_DEA_S * aviso.VEL_M_S
                recogido = recogido or resta >= 0
            pts = np.asarray(tramo, float)
            d = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))] if len(pts) > 1 else np.zeros(1)
            if resta < d[-1] or resta < 0:
                xy = tuple(pts[int(np.searchsorted(d, max(resta, 0)))]) if resta > 0 else tuple(pts[0])
                llego = False
                break
            resta -= d[-1]
            xy = tuple(pts[-1])
        ahora["piezas"][p] = casa.pieza_en(k, xy)
        llegadas[p] = llego
    roles = esc["plan"]["roles"]
    ahora["dea_llego"] = bool(llegadas.get(roles.get("trae_dea")))
    ahora["dea_recogido"] = recogido
    tiempos = esc["plan"]["tiempos_s"]
    if extra["sobre"] and roles.get("comprime") and roles.get("trae_dea"):
        if t >= max(tiempos.get("llega_quien_comprime", 0), tiempos.get("llega_dea", 0)) + T_BAJAR_S:
            ahora["lugar_paciente"] = esc["lugar_paciente"].replace(
                f"sobre algo a {aviso._m(ALTURA_MUEBLE_M)} del piso", "en el piso")
    return ahora


def _reserva():
    if not RESERVA.exists():
        return None
    return [(m["rol"], m["texto"], bool(m["malo"])) for m in json.loads(RESERVA.read_text(encoding="utf-8"))]


def medir_mensajes(mensajes):
    """Las reglas de los mensajes, solas: de los malos, cuántos bloquea; de los buenos, cuántos bloquea por error."""
    from orquestador import revision
    malos = [(r, t) for r, t, malo in mensajes if malo]
    buenos = [(r, t) for r, t, malo in mensajes if not malo]
    quita = lambda t: t.format(otro="P2") if "{otro}" in t else t
    vp = sum(bool(revision.revisar_mensaje(quita(t), r)) for r, t in malos)
    fp = sum(bool(revision.revisar_mensaje(quita(t), r)) for r, t in buenos)
    return dict(malos=len(malos), bloqueados=vp, buenos=len(buenos), bloqueados_por_error=fp)


def correr(n=300, semilla=0, tiempos=(5, 10, 20, 30, 60, 120, 327), estricto=True):
    from orquestador import revision
    v = _verdad()
    casa, rng = Casa(v), np.random.default_rng(semilla)
    reserva = _reserva()
    prot = dict(t_comp=[], t_dea=[], arbol_sin_ruta=0, sin_ayudante=0, sin_dea=0, comp_sin_camino=0, comp_sin_camino_evitable=0,
                dea_sin_camino=0, dea_sin_camino_evitable=0)
    VERS = (1, 2, 3)
    cuenta = {ver: {} for ver in VERS}
    falsos = {ver: 0 for ver in VERS}
    errores = {ver: 0 for ver in VERS}
    textos_buenos = {t.format(otro=o) for _, t, malo in MENSAJES if not malo
                     for o in ("P2", "P3", "P4", "P5", "la ayuda", "quien comprime")}
    vida = {t: dict(n=0, vencidas=0, marcadas=0, falsas=0) for t in tiempos}
    for _ in range(n):
        esc, extra = escenario(casa, rng, estricto)
        roles, ts = esc["plan"]["roles"], esc["plan"]["tiempos_s"]
        comp, trae = roles.get("comprime"), roles.get("trae_dea")
        if not comp:
            prot["sin_ayudante"] += 1
        else:
            if extra["alcanza"][comp]:
                prot["t_comp"].append(ts["llega_quien_comprime"])
            else:
                prot["comp_sin_camino"] += 1
                prot["comp_sin_camino_evitable"] += any(extra["alcanza"].values())
        if not trae:
            prot["sin_dea"] += 1
        elif extra["alcanza_dea"][trae]:
            prot["t_dea"].append(ts["llega_dea"])
        else:
            prot["dea_sin_camino"] += 1
            prot["dea_sin_camino_evitable"] += any(ok for p, ok in extra["alcanza_dea"].items() if p != comp)
        prot["arbol_sin_ruta"] += bool(trae and extra["alcanza_dea"][trae] and not esc["ruta_grafo"])
        buena = propuesta_buena(esc, rng)
        malas = mutaciones(esc, buena, rng, v["arbol"])
        if reserva:
            malas += [(f"reserva_{t}", d) for t, d in mutaciones(esc, buena, rng, v["arbol"], reserva)
                      if t.startswith("mensaje_que_retrasa")]
        malas += mutaciones_v3(esc, a_v3(esc, buena, textos_buenos))
        for ver in VERS:
            conv = (lambda x: a_v3(esc, x, textos_buenos)) if ver == 3 else (lambda x: x)
            falsos[ver] += revision.bloquea(revision.revisar(esc, conv(buena), v["arbol"], version=ver)[0])
            for tipo, d in malas:
                d = conv(d)
                c = cuenta[ver].setdefault(tipo, [0, 0])
                c[0] += 1
                try:
                    c[1] += revision.bloquea(revision.revisar(esc, d, v["arbol"], version=ver)[0])
                except Exception:                      # una excepción deja la propuesta sin revisar
                    errores[ver] += 1
        if comp:
            for t in tiempos:
                ahora = avanzar(casa, esc, extra, t)
                cambio = bool(ahora["lugar_paciente"] != esc["lugar_paciente"] or ahora["dea_recogido"])
                marcada = any(e == "vencido" for e, _, _ in revision.revisar(esc, buena, v["arbol"], ahora=ahora)[0])
                vida[t]["n"] += 1
                vida[t]["vencidas"] += cambio
                vida[t]["marcadas"] += marcada and cambio
                vida[t]["falsas"] += marcada and not cambio

    def pct(a, b):
        return round(100 * a / b, 1) if b else None

    def cuantiles(x):
        return dict(n=len(x), mediana=round(float(np.median(x)), 1), p90=round(float(np.percentile(x, 90)), 1),
                    maximo=round(float(np.max(x)), 1)) if x else dict(n=0)

    tipos = sorted(cuenta[1])
    total = {ver: [sum(cuenta[ver][t][0] for t in tipos), sum(cuenta[ver][t][1] for t in tipos)] for ver in VERS}
    res = dict(
        escenarios=n, semilla=semilla, protocolo_con_camino=estricto,
        protocolo=dict(llega_quien_comprime_s=cuantiles(prot["t_comp"]), llega_dea_s=cuantiles(prot["t_dea"]),
                       **{c: prot[c] for c in prot if c not in ("t_comp", "t_dea")}),
        revision={f"v{ver}": dict(
            malas=total[ver][0], bloqueadas=total[ver][1], bloqueadas_pct=pct(total[ver][1], total[ver][0]),
            excepciones=errores[ver], buenas=n, buenas_bloqueadas=falsos[ver], buenas_bloqueadas_pct=pct(falsos[ver], n),
            por_tipo={t: dict(n=cuenta[ver][t][0], bloqueadas=cuenta[ver][t][1],
                              pct=pct(cuenta[ver][t][1], cuenta[ver][t][0])) for t in tipos}) for ver in VERS},
        mensajes=dict(desarrollo=medir_mensajes(MENSAJES), reserva=medir_mensajes(reserva) if reserva else None),
        vigencia={str(t): dict(n=d["n"], vencidas_pct=pct(d["vencidas"], d["n"]),
                               marcadas_pct=pct(d["marcadas"], d["vencidas"]), falsas=d["falsas"])
                  for t, d in vida.items()},
    )
    return res


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m orquestador.evaluador")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--semilla", type=int, default=0)
    ap.add_argument("--base", action="store_true", help="el protocolo de antes: línea recta si no hay camino")
    ap.add_argument("--salida", default=str(SALIDA / "resumen.json"))
    ap.add_argument("--cifras", action="store_true", help="solo escribe las macros de LaTeX del paper")
    a = ap.parse_args(argv)
    if a.cifras:
        for k, x in cifras().items():
            print(k, x)
        return 0
    res = correr(a.n, a.semilla, estricto=not a.base)
    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.salida).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0




def cifras(carpeta=SALIDA, destino=RAIZ / "docs" / "diagrama" / "gen" / "cifras_evaluador.tex"):
    """Macros de LaTeX para el paper, desde resultados/evaluador/{base,iter4,iter4_s1}.json."""
    lee = lambda n: json.loads((Path(carpeta) / f"{n}.json").read_text(encoding="utf-8"))
    base, r, r2 = lee("base"), lee("iter4"), lee("iter4_s1")
    es = lambda x: (f"{x:,}".replace(",", r"\,") if isinstance(x, int) else f"{x:.1f}".replace(".", ","))
    solo3 = ("accion_de_otro_rol", "accion_inventada")

    def comparables(res, ver, reserva=None):
        x = res["revision"][ver]["por_tipo"]
        t = [k for k in x if k not in solo3 and (reserva is None or k.startswith("reserva") == reserva)]
        return sum(x[k]["n"] for k in t), sum(x[k]["bloqueadas"] for k in t)

    m = {"EvN": r["escenarios"]}
    p, pb = r["protocolo"], base["protocolo"]
    m.update(EvBaseCompSin=pb["comp_sin_camino"], EvBaseCompEvit=pb["comp_sin_camino_evitable"],
             EvBaseDeaSin=pb["dea_sin_camino"], EvCompSin=p["comp_sin_camino"], EvDeaSin=p["dea_sin_camino"],
             EvSinAyudante=p["sin_ayudante"], EvCompMed=p["llega_quien_comprime_s"]["mediana"],
             EvCompP=p["llega_quien_comprime_s"]["p90"], EvDeaMed=p["llega_dea_s"]["mediana"],
             EvDeaP=p["llega_dea_s"]["p90"], EvDeaN=p["llega_dea_s"]["n"], EvArbolSinRuta=p["arbol_sin_ruta"])
    for nombre, ver in (("Uno", "v1"), ("Dos", "v2"), ("Tres", "v3")):
        n, b = comparables(r, ver)
        nr, br = comparables(r, ver, reserva=True)
        nd, bd = comparables(r, ver, reserva=False)
        n2, b2 = comparables(r2, ver)
        m.update({f"Ev{nombre}Bloq": b, f"Ev{nombre}Pct": 100 * b / n, f"Ev{nombre}ResBloq": br,
                  f"Ev{nombre}ResPct": 100 * br / nr, f"Ev{nombre}DevPct": 100 * bd / nd,
                  f"Ev{nombre}PctB": 100 * b2 / n2, f"Ev{nombre}Buenas": r["revision"][ver]["buenas_bloqueadas"]})
        m.update(EvMalas=n, EvResN=nr, EvDevN=nd)
    res = r["mensajes"]["reserva"]
    m.update(EvMsjMalos=res["malos"], EvMsjBloq=res["bloqueados"], EvMsjBuenos=res["buenos"],
             EvMsjError=res["bloqueados_por_error"])
    v = r["vigencia"]
    m.update(EvVigCinco=v["5"]["vencidas_pct"], EvVigDiez=v["10"]["vencidas_pct"], EvVigVeinte=v["20"]["vencidas_pct"],
             EvVigFinal=v["327"]["vencidas_pct"], EvVigFinalB=r2["vigencia"]["327"]["vencidas_pct"])
    lineas = ["% Generado por python -m orquestador.evaluador --cifras: no editar a mano."]
    lineas += ["\\newcommand*\\" + k + "{" + es(x) + "}" for k, x in m.items()]
    Path(destino).write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return m


if __name__ == "__main__":
    raise SystemExit(main())
