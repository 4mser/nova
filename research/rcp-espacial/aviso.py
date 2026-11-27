"""Generador de problemas y aviso ante un posible paro: la estructura de ContextMatters (arXiv 2506.15828), en código.

ContextMatters: un LLM genera el problema PDDL desde el grafo 3D y la meta, un planificador lo resuelve, se comprueba
contra la escena y, si no se puede, se relaja la meta de a un escalón. Aquí, para la v0 del 7-12, el dominio es fijo,
el problema lo arma código (milisegundos y ninguna decisión clínica de un LLM, como en los protocolos de NOVA) y el
«planificador» es una asignación de roles por tiempo de llegada, que con pocas personas se resuelve probando todas.

El sistema actúa en el momento con los colaboradores que están ahí: no avisa a servicios de emergencia (decisión
de diseño de Benja, 26-11; las guías de RCP sí lo incluyen, va a la revisión médica).

Metas, de la más completa a la más relajada:
    G0  comprimir y traer el DEA                     (paciente ubicado, 2+ colaboradores ubicados, DEA ubicado)
    G1  comprimir                                    (paciente ubicado, 1+ colaborador ubicado)
    G2  aviso general por voz y Notife               (paciente ubicado, nadie más ubicado)
    G3  aviso general: busquen al paciente           (no se sabe dónde está)
Con colaboradores de sobra, el más cercano que queda se prepara para relevar las compresiones.
El aviso automático (Notife a todos los colaboradores, contactos y evento a NOVA) sale siempre, en cualquier meta.

Los textos son de partida: hay que revisarlos con un médico antes de usarlos con personas.
Diseño: docs/diseno_personas_aviso.md.
"""
import math
import re
import unicodedata
from itertools import permutations

VEL_M_S = 1.2            # caminar rápido dentro de una casa
T_TOMAR_DEA_S = 3.0
FRESCURA_S = 5.0         # una posición más vieja que esto no sirve para asignar roles
# Un paciente colapsado casi no se mueve, y la cámara lo pierde cuando alguien se arrodilla a su lado: su última
# posición sirve más tiempo. Valor de partida, sin medir.
FRESCURA_PACIENTE_S = 30.0
ALTURA_PISO_M = 0.3      # torso bajo esto: está en el piso
METAS = ("G0", "G1", "G2", "G3")
# Estados del gemelo que lo sacan de los colaboradores. «sin_dato» (el reloj calló, o no tiene) NO está: alguien sin
# reloj ayuda igual si está ubicado, porque lo que cuenta para un rol es su posición, no sus signos.
ESTADOS_SIN_ROL = ("sospecha_paro", "aviso")
# Notife / SIE (Barbarita Lara): la central difunde por radio FM, en audio codificado, a todos los celulares cercanos,
# sin internet ni red celular. Un solo sentido y sin destinatario; no hay cifras públicas de capacidad, así que el
# mensaje se limita a lo de un SMS. En la v0 el canal es simulado (no hay API pública conocida).
NOTIFE_MAX = 160

DOMINIO_PDDL = """(define (domain rcp)
  (:requirements :strips :typing)
  (:types persona lugar - object  paciente ayudante - persona)
  (:predicates (en ?x - persona ?l - lugar) (dea-en ?l - lugar) (libre ?a - ayudante) (lleva-dea ?a - ayudante)
               (avisados) (confirmado ?p - paciente) (comprimiendo ?p - paciente) (dea-junto ?p - paciente))
  (:action ir :parameters (?a - ayudante ?desde ?hasta - lugar)
    :precondition (en ?a ?desde) :effect (and (en ?a ?hasta) (not (en ?a ?desde))))
  (:action avisar-colaboradores :parameters () :precondition () :effect (avisados))
  (:action confirmar :parameters (?a - ayudante ?p - paciente ?l - lugar)
    :precondition (and (en ?a ?l) (en ?p ?l)) :effect (confirmado ?p))
  (:action comprimir :parameters (?a - ayudante ?p - paciente ?l - lugar)
    :precondition (and (en ?a ?l) (en ?p ?l) (confirmado ?p) (libre ?a))
    :effect (and (comprimiendo ?p) (not (libre ?a))))
  (:action tomar-dea :parameters (?a - ayudante ?l - lugar)
    :precondition (and (en ?a ?l) (dea-en ?l) (libre ?a)) :effect (and (lleva-dea ?a) (not (dea-en ?l))))
  (:action poner-dea :parameters (?a - ayudante ?p - paciente ?l - lugar)
    :precondition (and (en ?a ?l) (en ?p ?l) (lleva-dea ?a)) :effect (dea-junto ?p)))"""


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _m(x):
    return f"{x:.1f}".replace(".", ",") + " m"


def _d(camino, a, b):
    """Metros entre dos puntos: por el camino que entregue la función `camino(a, b)`, o en línea recta si no hay."""
    return camino(a, b) if camino is not None else _dist(a, b)


def _fresco(g, ahora, limite=FRESCURA_S):
    """Posición reciente y ligada a esta persona: si el video duda de su identidad, la posición es solo la última
    conocida y no sirve ni para asignar roles ni para decir dónde está el paciente ahora."""
    if g.pos is None or g.t_pos is None or not g.pos_ligada:
        return False
    # tras confirmar la identidad solo vale una posición nueva: la de antes de la duda puede ser de otra persona
    return getattr(g, "pos_vigente", True) and ahora - g.t_pos <= limite


def _paciente_fresco(p, ahora):
    return _fresco(p, ahora, FRESCURA_PACIENTE_S)


def _paciente(gemelos, paciente):
    """El gemelo del paciente; si no existe (se purgó o el id viene mal), uno vacío: sin posición, se busca."""
    if paciente in gemelos:
        return gemelos[paciente]
    from personas import Gemelo
    return Gemelo(paciente, rol="paciente")


def _ids_pddl(ids):
    """Nombres válidos y distintos para PDDL: los id vienen de la red y pueden traer cualquier cosa."""
    out, usados = {}, set()
    for i in ids:
        base = re.sub(r"[^a-z0-9_-]", "_", str(i).lower()).strip("_-") or "x"
        if not base[0].isalpha():
            base = "x" + base
        nombre, k = base, 2
        while nombre in usados:
            nombre, k = f"{base}-{k}", k + 1
        usados.add(nombre)
        out[i] = nombre
    return out


def _ascii(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


# Nombre del mundo (sin tildes, como sale de estado_mundo.ES) -> con artículo y tildes, para decirlo en voz alta.
ARTICULO = {
    "piso": "el piso", "alfombra": "la alfombra", "cama": "la cama", "sofa": "el sofá", "sillon": "el sillón",
    "silla": "la silla", "pantalla": "la pantalla", "vaso": "el vaso", "mesa": "la mesa", "escritorio": "el escritorio", "mesa de centro": "la mesa de centro",
    "meson": "el mesón", "isla de cocina": "la isla de cocina", "banca": "la banca", "banqueta": "la banqueta",
    "pouf": "el pouf", "cojin": "el cojín", "almohada": "la almohada", "frazada": "la frazada",
    "persona": "la persona", "escalera": "la escalera", "escalon": "el escalón",
    "escalera mecanica": "la escalera mecánica", "agua": "el agua", "piscina": "la piscina", "tina": "la tina",
    "ducha": "la ducha", "cocina": "la cocina", "horno": "el horno", "chimenea": "la chimenea", "calle": "la calle",
    "pared": "la pared", "puerta": "la puerta", "mueble": "el mueble", "closet": "el clóset", "comoda": "la cómoda",
    "estante": "el estante", "repisa": "la repisa", "WC": "el WC", "lavamanos": "el lavamanos",
    "refrigerador": "el refrigerador", "planta": "la planta", "caja": "la caja", "lampara": "la lámpara",
    "televisor": "el televisor", "ventana": "la ventana", "cortina": "la cortina", "techo": "el techo",
    "pasto": "el pasto", "vereda": "la vereda", "tierra": "la tierra", "arena": "la arena", "auto": "el auto",
    "baranda": "la baranda", "pilar": "el pilar", "asiento": "el asiento", "cuna": "la cuna",
    "lavadora": "la lavadora", "cuadro": "el cuadro", "espejo": "el espejo", "computador": "el computador",
    "monitor": "el monitor", "canasto": "el canasto", "bolso": "el bolso", "juguete": "el juguete",
    "radiador": "el radiador", "ventilador": "el ventilador", "basurero": "el basurero", "florero": "el florero",
    "libro": "el libro", "luz": "la luz", "mesa de pool": "la mesa de pool", "barra": "la barra",
    "botella": "la botella", "flores": "las flores", "reloj": "el reloj", "toalla": "la toalla", "ropa": "la ropa",
    "bicicleta": "la bicicleta", "lavavajillas": "el lavavajillas", "microondas": "el microondas",
    "letrero": "el letrero",
}


def con_articulo(nombre):
    """«mesa» -> «la mesa», «lampara» -> «la lámpara». Un nombre que no está en ARTICULO se deja tal cual."""
    return ARTICULO.get(nombre, nombre)


# Referencia para decir dónde está algo: un objeto que se vea y se reconozca desde cualquier parte de la pieza.
GRANDE_M = 0.5                 # dimensión mayor mínima
VISTA_M = (0.3, 2.0)           # el centro o la altura máxima caen entre estos (a la altura de los ojos)
COLGANTE_M = 1.8               # un objeto que empieza más arriba cuelga del techo (lámpara, ventilador)
APOYADO_M = 0.3                # un objeto que empieza más arriba que esto y toca a otro por debajo está sobre él
SALTO_REF = 1000.0             # castigo al que no sirve: cualquiera que sirva gana, sin importar la distancia


def _apoyado(o, objs):
    """Está sobre otro objeto: su base queda a la altura de la parte de arriba de uno que tiene debajo."""
    base = o.get("altura_min_m")
    if base is None or base < APOYADO_M:
        return False
    for b in objs:
        tope = b.get("altura_max_m")
        if b is o or tope is None or abs(tope - base) > 0.15:
            continue
        radio = max(b.get("dims_m", [1.0, 1.0])[:2]) / 2 + 0.1   # la misma holgura que estado_mundo.grafo_escena
        if _dist(b["centro"], o["centro"]) <= radio:
            return True
    return False


def _sirve_de_referencia(o, objs):
    """Grande, a la altura de la vista, sin colgar del techo y sin estar sobre otro objeto. Lo que el objeto no
    trae (dims_m, alturas) no lo descarta."""
    dims = o.get("dims_m")
    z = [v for v in (o["centro"][2] if len(o["centro"]) > 2 else None, o.get("altura_max_m")) if v is not None]
    colgante = o.get("altura_min_m") is not None and o["altura_min_m"] >= COLGANTE_M
    return ((dims is None or max(dims) >= GRANDE_M)
            and (not z or any(VISTA_M[0] <= v <= VISTA_M[1] for v in z))
            and not colgante and not _apoyado(o, objs))


def referencia(mundo, pos):
    """«a 2,0 m de la mesa»: el objeto del mundo que mejor sirve de punto de referencia (no el piso).

    Puntaje = distancia en metros, más SALTO_REF si no sirve de referencia (_sirve_de_referencia). Gana el menor:
    el más cercano entre los que sirven y, si ninguno sirve, el más cercano de todos."""
    objs = [o for o in (mundo.get("superficies") or []) + (mundo.get("objetos") or [])
            if isinstance(o, dict) and o.get("categoria") not in ("suelo", "estructura") and o.get("centro")]
    if not objs:
        return "en la pieza escaneada"
    o = min(objs, key=lambda o: _dist(o["centro"], pos) + (0.0 if _sirve_de_referencia(o, objs) else SALTO_REF))
    nombre = con_articulo(o.get("nombre", "un objeto"))
    de = "del " + nombre[3:] if nombre.startswith("el ") else f"de {nombre}"
    return f"a {_m(_dist(o['centro'], pos))} {de}"


def lugar_paciente(mundo, g, ahora=None):
    if g.pos is None:
        return "lugar desconocido"
    donde = "en el piso" if g.pos[2] < ALTURA_PISO_M else f"sobre algo a {_m(g.pos[2])} del piso"
    texto = f"{g.postura or 'postura desconocida'} {donde}, {referencia(mundo, g.pos)}"
    if ahora is not None and g.t_pos is not None and not _paciente_fresco(g, ahora):
        texto = f"última posición conocida, hace {ahora - g.t_pos:.0f} s: {texto}"
    return texto


def generar_problema(mundo, gemelos, paciente, ahora, dea=None, meta="G0", camino=None):
    """Problema: quién está, dónde y qué tan lejos. Devuelve los hechos y el mismo problema en PDDL.
    `camino(a, b) -> metros` (caminos.distancia_por_piso) reemplaza la línea recta en las distancias."""
    p = _paciente(gemelos, paciente)
    # colaboradores: ubicados hace poco y sin una alerta propia (a quien tiene sus signos en aviso no se le pide
    # comprimir)
    ayudantes = [g for k, g in gemelos.items() if k != paciente and g.rol != "paciente"
                 and g.estado not in ESTADOS_SIN_ROL and _fresco(g, ahora)]
    hechos = dict(paciente=paciente, paciente_pos=p.pos, paciente_fresco=_paciente_fresco(p, ahora),
                  ayudantes={g.id: g.pos for g in ayudantes},
                  dea=tuple(dea["pos"]) if dea and dea.get("pos") else None, meta=meta)
    nom = _ids_pddl([paciente] + list(hechos["ayudantes"]))
    pid = nom[paciente]
    objs = [f"{pid} - paciente"] + [f"{nom[a]} - ayudante" for a in hechos["ayudantes"]]
    lugares = [f"l-{pid}"] + [f"l-{nom[a]}" for a in hechos["ayudantes"]] + (["l-dea"] if hechos["dea"] else [])
    init = [f"(en {pid} l-{pid})"] + [f"(en {nom[a]} l-{nom[a]}) (libre {nom[a]})" for a in hechos["ayudantes"]]
    if hechos["dea"]:
        init.append("(dea-en l-dea)")
    comentarios = []
    if p.pos is not None:
        for a, pos in hechos["ayudantes"].items():
            comentarios.append(f"; {nom[a]} esta a {_m(_d(camino, pos, p.pos))} de {pid}")
        if hechos["dea"]:
            comentarios.append(f"; el DEA esta a {_m(_d(camino, hechos['dea'], p.pos))} de {pid}")
    goal = {"G0": f"(and (avisados) (comprimiendo {pid}) (dea-junto {pid}))",
            "G1": f"(and (avisados) (comprimiendo {pid}))"}.get(meta, "(avisados)")
    pddl = (f"(define (problem paro-{pid}) (:domain rcp)\n  (:objects {' '.join(objs)} {' '.join(lugares)} - lugar)\n"
            f"  (:init {' '.join(init)})\n" + "".join(f"  {c}\n" for c in comentarios) + f"  (:goal {goal}))")
    return dict(hechos=hechos, pddl=pddl)


def resolver(problema, camino=None):
    """Asigna roles minimizando primero la llegada de quien comprime y después la del DEA. None si no se puede.
    `camino(a, b) -> metros` reemplaza la línea recta (por defecto)."""
    h = problema["hechos"]
    meta, pp, ay = h["meta"], h["paciente_pos"], h["ayudantes"]
    if meta == "G3":
        return dict(roles={}, tiempos_s={})
    if pp is None or not h["paciente_fresco"]:
        return None
    if meta == "G2":
        return dict(roles={}, tiempos_s={})
    # `camino` devuelve math.inf cuando no hay camino por el piso: a esa persona no se le da un rol que no puede
    # cumplir (antes se medía en línea recta, a través del muro)
    ay = {a: pos for a, pos in ay.items() if math.isfinite(_d(camino, pos, pp))}
    if meta == "G1" and len(ay) >= 1:
        comp = min(ay, key=lambda a: _d(camino, ay[a], pp))
        otros = sorted((a for a in ay if a != comp), key=lambda a: _d(camino, ay[a], pp))
        roles = dict(comprime=comp, **(dict(releva=otros[0]) if otros else {}))
        return dict(roles=roles, tiempos_s=dict(llega_quien_comprime=round(_d(camino, ay[comp], pp) / VEL_M_S, 1)))
    if meta == "G0" and len(ay) >= 2 and h["dea"] is not None:
        dea = h["dea"]
        mejor = None
        for comp, trae in permutations(ay, 2):
            t_comp = _d(camino, ay[comp], pp) / VEL_M_S
            t_dea = (_d(camino, ay[trae], dea) + _d(camino, dea, pp)) / VEL_M_S + T_TOMAR_DEA_S
            clave = (round(t_comp, 1), round(t_dea, 1))
            if math.isfinite(t_dea) and (mejor is None or clave < mejor[0]):
                mejor = (clave, comp, trae)
        if mejor is None:                 # nadie puede traer el DEA por el piso: se relaja a G1
            return None
        (t_comp, t_dea), comp, trae = mejor
        resto = sorted((a for a in ay if a not in (comp, trae)), key=lambda a: _d(camino, ay[a], pp))
        roles = dict(comprime=comp, trae_dea=trae, **(dict(releva=resto[0]) if resto else {}))
        return dict(roles=roles, tiempos_s=dict(llega_quien_comprime=t_comp, llega_dea=t_dea))
    return None


def motivo(problema):
    h = problema["hechos"]
    if h["paciente_pos"] is None or not h["paciente_fresco"]:
        return "no se sabe dónde está el paciente ahora"
    if not h["ayudantes"]:
        return "no hay ningún colaborador ubicado cerca"
    if h["meta"] == "G0" and h["dea"] is None:
        return "no se sabe dónde está el DEA"
    if h["meta"] == "G0" and len(h["ayudantes"]) >= 2:
        return "nadie tiene camino por el piso para traer el DEA"
    if h["meta"] == "G0":
        return "hace falta un segundo colaborador para traer el DEA sin dejar solo al paciente"
    return "no se puede cumplir"


def comprobar(plan, gemelos, ahora, paciente):
    """Comprobación contra la escena (el grounding de ContextMatters): cada rol apunta a una persona que existe,
    no es el paciente y tiene posición fresca. Sirve también para revisar en el paro un plan calculado antes."""
    fallas = []
    for rol, quien in plan["roles"].items():
        g = gemelos.get(quien)
        if g is None:
            fallas.append(f"{rol}: {quien} no existe")
        elif quien == paciente:
            fallas.append(f"{rol}: es el paciente")
        elif not _fresco(g, ahora):
            fallas.append(f"{rol}: la posición de {quien} es vieja")
    return fallas


def instrucciones(mundo, gemelos, paciente, plan, dea, camino=None):
    p, roles, out = _paciente(gemelos, paciente), plan["roles"], []
    lugar = lugar_paciente(mundo, p)
    if roles.get("comprime"):
        a = gemelos[roles["comprime"]]
        t = f"{a.id}: ve donde {paciente}, a {_m(_d(camino, a.pos, p.pos))} de ti ({lugar}). "
        if len(roles) == 1:
            t += "Ya se avisó a los demás colaboradores. "
        t += ("Mira si responde y si respira con normalidad. Si no, empieza las compresiones en el centro del pecho, "
              "fuerte y rápido, 100 a 120 por minuto, y no pares.")
        if p.pos[2] >= ALTURA_PISO_M:
            t += " Si está en una cama o un sofá y llega ayuda, bájenlo al piso entre dos sin demorar las compresiones."
        out.append(dict(para=a.id, rol="comprime", texto=t, metronomo=110))
    if roles.get("trae_dea"):
        b = gemelos[roles["trae_dea"]]
        t = (f"{b.id}: trae el DEA, que está a {_m(_d(camino, b.pos, dea['pos']))} de ti "
             f"({referencia(mundo, dea['pos'])}), y llévalo donde {paciente}.")
        out.append(dict(para=b.id, rol="trae_dea", texto=t))
    if roles.get("releva"):
        c = gemelos[roles["releva"]]
        out.append(dict(para=c.id, rol="releva", texto=f"{c.id}: ve donde {paciente} ({lugar}) y prepárate para "
                                                        f"turnarte con {roles['comprime']} en las compresiones cada "
                                                        "2 minutos, sin pausas largas."))
    return out


def _notife(paciente, lugar, buscar):
    """A lo más NOTIFE_MAX caracteres ASCII. Si no cabe, se acorta el lugar y nunca lo que hay que hacer."""
    cabeza = _ascii(f"Emergencia: busquen a {paciente}, posible paro cardiaco" if buscar else
                    f"Emergencia: {paciente} posible paro cardiaco")
    cola = ". Si estas cerca, ven ahora."
    if not lugar:
        return (cabeza + cola)[-NOTIFE_MAX:]
    lugar = _ascii(lugar)
    cabe = NOTIFE_MAX - len(cabeza) - len(cola) - 2
    if len(lugar) > cabe:
        lugar = lugar[:max(cabe - 3, 0)] + "..."
    return f"{cabeza}, {lugar}{cola}"


def avisos(mundo, gemelos, paciente, meta, ahora):
    p = _paciente(gemelos, paciente)
    lugar = lugar_paciente(mundo, p, ahora)
    out = [dict(destino="contactos", automatico=True, simulado=True,
                texto=f"Emergencia con {paciente}: posible paro cardíaco ({lugar}). Los colaboradores del lugar "
                      "ya están actuando."),
           dict(destino="nova", automatico=True, texto=f"Evento sospecha_paro de {paciente} al núcleo de NOVA.",
                mensaje={"v": 1, "tipo": "evento", "est": "rcp-espacial",
                                                          "t": int(ahora * 1000), "trip": paciente,
                                                          "evento": "sospecha_paro"})]
    vieja = p.pos is not None and not _paciente_fresco(p, ahora)
    if p.pos is None:
        corto = _notife(paciente, None, buscar=True)
    else:
        corto = _notife(paciente, lugar, buscar=vieja)
    out.append(dict(destino="notife", automatico=True, simulado=True, sentido="difusion", texto=corto))
    if meta == "G2":
        out.append(dict(destino="voz", texto=f"Emergencia: {paciente} puede estar en paro, {lugar}. "
                                             "Si estás cerca, ven ahora."))
    if meta == "G3":
        extra = f" {lugar[0].upper()}{lugar[1:]}." if vieja else ""
        out.append(dict(destino="voz", texto=f"Emergencia: busquen a {paciente}, puede estar en paro cardíaco.{extra}"))
    return out


def planificar(mundo, gemelos, paciente, ahora, dea=None, camino=None):
    """Generar → resolver → comprobar → relajar, como el bucle de ContextMatters. `camino(a, b) -> metros` es opcional
    (caminos.distancia_por_piso): sin él las distancias son en línea recta."""
    relajaciones = []
    for meta in METAS:
        prob = generar_problema(mundo, gemelos, paciente, ahora, dea, meta, camino)
        plan = resolver(prob, camino)
        fallas = comprobar(plan, gemelos, ahora, paciente) if plan else []
        if plan is not None and not fallas:
            break
        relajaciones.append(f"{meta}: {', '.join(fallas) if fallas else motivo(prob)}")
    return dict(meta=meta, roles=plan["roles"], tiempos_s=plan["tiempos_s"], relajaciones=relajaciones,
                problema=prob["pddl"], instrucciones=instrucciones(mundo, gemelos, paciente, plan, dea, camino),
                avisos=avisos(mundo, gemelos, paciente, meta, ahora))
