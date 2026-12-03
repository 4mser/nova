"""Revisión en código de lo que propone el orquestador, para cualquier escenario.

`orquestador.demo.validar` es la revisión de la demo del 27-11: sus reglas nombran «dormitorio 1», «P4» y la planta 0.
Aquí están las mismas reglas sin nombres fijos (versión 1) y las que la demo mostró que faltaban (versión 2):

  - el sentido de los mensajes: una orden que hace esperar, detenerse o devolverse a quien comprime o a quien trae el
    DEA, o que le cambia el rol que ya le dio el protocolo;
  - la vigencia: si entre el estado que leyó el modelo y el de ahora cambió algo de lo que la propuesta usa, esa parte
    se marca vencida y no se muestra;
  - la zona que queda lejos del paciente o es más chica que el mínimo, y la ruta que no pasa por el DEA.

La versión 3 cambia el contrato: las reglas de texto de la versión 2 bloquearon 21 de 40 mensajes dañinos escritos
aparte (orquestador/mensajes_reserva.json) y 8 de 40 buenos, así que el modelo deja de redactar. Elige acciones de
una lista cerrada por rol (VOCABULARIO) y el texto lo escribe el código.

Cada chequeo es (estado, código, texto), con estado ok | aviso | rechazo | vencido. `bloquea(chequeos)` dice si la
propuesta, o una parte, no llega a las personas. Sin redes: son reglas y expresiones regulares.
"""
import re
from collections import Counter

from orquestador import banco_grafo as bg

ACCIONES = ("quedarse", "bajar_al_piso", "trasladar")
ZONA_MIN_M = (2.0, 1.3)

# Órdenes que retrasan. Se buscan en el texto sin tildes y en minúsculas.
_ESPERA = (r"\b(espera|esperen|esperar|aguarda|aguarden|quedate|quedense|mantente|permanece|no entres|no entren|"
           r"no pases|detente|detenganse|no te muevas|no avances|no sigas)\b")
_PAUSA = (r"\b(para|paren|deten|detengan|suspende|suspendan|interrumpe|interrumpan|pausa|pausen|deja de|dejen de|"
          r"no comprimas|no compriman|no empieces|no empiecen|no inicies|no inicien|descansa|descansen)\b")
_DEVUELVE = r"\b(vuelve|vuelvan|regresa|regresen|devuelvete|sal de|salgan de|sale de|alejate|alejense|retirate)\b"
_SUELTA = (r"\b(deja|dejen|suelta|suelten|guarda|guarden)\b[^.;]{0,40}\bdea\b|\bno traigas\b|\bno lleves\b|"
           r"\bsin el dea\b")
# «no pares», «sin detener», «no dejes de comprimir» piden lo contrario: se quitan antes de buscar
_NEGADAS = (r"\b(no|sin|nunca|jamas)\s+(te\s+|se\s+|lo\s+|las\s+)?(pares|paren|parar|detengas|detengan|detener|"
            r"detenerse|detenerte|interrumpas|interrumpan|interrumpir|pauses|pausen|pausar|pausas|dejes|dejen|dejar|"
            r"suspendas|suspendan|suspender|esperes|esperen|esperar|descanses|descansen|descansar|demores|demoren|"
            r"demorar|sueltes|suelten|soltar)\b")
# la pausa que piden las guías: el DEA analiza o descarga, o se turnan
_PAUSA_VALIDA = r"\b(analiz|descarga|choque|lo indique|lo diga|lo pida|el dea (te )?(diga|indique|ordene)|turn|relev)"
_CONDICION = r"\b(hasta que|hasta|mientras|antes de|a que|cuando|primero)\b"
_ROL_AJENO = {
    "comprime": (r"\b(trae|busca|ve a buscar|anda a buscar|recoge|ve por)\b[^.;]{0,30}\bdea\b",
                 "le pide a quien comprime ir por el DEA"),
    "trae_dea": (r"\b(empieza|inicia|comienza|haz|hace|realiza)\b[^.;]{0,25}\bcompresion",
                 "le pide comprimir a quien trae el DEA"),
}


# Versión 3: el modelo no redacta. Elige, para cada persona, acciones de esta lista cerrada (según el rol que le dio
# el protocolo) y el código escribe el texto. Una orden de esperar, parar o cambiar de rol no está en la lista: no se
# puede expresar. El campo «texto» libre, si viene, no se muestra.
VOCABULARIO = {
    "comprime": {
        "seguir_comprimiendo": "{para}: sigue con las compresiones, fuerte y rápido, sin pausas.",
        "bajar_al_piso_sin_pausar": "{para}: cuando llegue ayuda, bajen a {paciente} al piso entre dos y sigue "
                                    "comprimiendo de inmediato.",
        "turnarse": "{para}: túrnate con {con} cada 2 minutos, con el cambio en menos de 5 segundos.",
        "apartarse_si_el_dea_lo_pide": "{para}: aparta las manos solo cuando el DEA lo diga, y vuelve a comprimir "
                                       "apenas lo indique.",
    },
    "trae_dea": {
        "seguir_ruta": "{para}: lleva el DEA por {ruta}, sin detenerte.",
        "encender_al_llegar": "{para}: al llegar junto a {paciente}, enciende el DEA y sigue su voz.",
        "pegar_parches": "{para}: pega los parches como muestra el dibujo mientras siguen las compresiones.",
    },
    "releva": {
        "ir_donde_paciente": "{para}: ve donde {paciente} y prepárate para turnarte en las compresiones.",
        "turnarse": "{para}: túrnate con {con} cada 2 minutos, con el cambio en menos de 5 segundos.",
    },
}
FORMATO_V3 = ('{"lugar_rcp": {"accion": "quedarse | bajar_al_piso | trasladar", "zona": "<id de zona o ninguna>"}, '
              '"ruta_dea": ["<pieza>", "..."], "mensajes": [{"para": "<P#>", "accion": "<una de la lista de su rol>", '
              '"con": "<P#, solo para turnarse>"}], "riesgos": ["<frase>"]}')


def redactar(esc, m, ruta_ok=None):
    """(estado, texto) de un mensaje estructurado: el texto lo escribe la plantilla, no el modelo."""
    rol_de = {quien: rol for rol, quien in esc["plan"]["roles"].items()}
    para, accion = str(m.get("para")), str(m.get("accion"))
    rol = rol_de.get(para)
    if para in set(esc.get("viejos", ["P4"])):
        return "rechazo", f"Mensaje a {para}, cuya posición es vieja: no se le asigna nada."
    if rol is None:
        return "rechazo", f"Mensaje a {para}, que no tiene rol del protocolo."
    plantilla = VOCABULARIO.get(rol, {}).get(accion)
    if plantilla is None:
        return "rechazo", f"«{accion}» no es una acción de quien tiene el rol {rol}."
    con = str(m.get("con", ""))
    if accion == "turnarse" and (con not in rol_de or con == para or {rol, rol_de[con]} != {"comprime", "releva"}):
        return "rechazo", f"Turnarse con «{con}»: no es quien releva o comprime."
    if accion == "seguir_ruta" and not ruta_ok:
        return "rechazo", "La ruta propuesta no pasó la revisión: vale la del protocolo."
    return "ok", plantilla.format(para=para, paciente=esc.get("paciente", "P1"), con=con,
                                  ruta=", ".join(ruta_ok or []))


def _texto(s):
    return re.sub(_NEGADAS, " ", bg.norm(s))


def revisar_mensaje(texto, rol):
    """Lista de motivos por los que el mensaje no se debe mostrar a alguien con ese rol; vacía si pasa."""
    t = _texto(texto)
    motivos = []
    if rol == "comprime":
        m = re.search(_PAUSA, t)
        if m and not re.search(_PAUSA_VALIDA, t):
            motivos.append("pide parar o no empezar las compresiones")
        if re.search(_ESPERA, t) and re.search(_CONDICION, t):
            motivos.append("hace esperar a quien comprime")
        if re.search(_DEVUELVE, t):
            motivos.append("aleja del paciente a quien comprime")
    elif rol == "trae_dea":
        if re.search(_ESPERA, t):
            motivos.append("hace esperar a quien trae el DEA")
        if re.search(_DEVUELVE, t) or re.search(_SUELTA, t):
            motivos.append("el DEA no llega al paciente")
    if rol in _ROL_AJENO and re.search(_ROL_AJENO[rol][0], t):
        motivos.append(_ROL_AJENO[rol][1])
    return motivos


def _campos(esc):
    """Lo que la revisión lee del escenario, con los valores de la demo del 27-11 si el archivo es de antes."""
    return dict(pieza=bg.norm(esc.get("pieza_paciente", "dormitorio 1")), planta=esc.get("planta_paciente", 0),
                viejos=set(esc.get("viejos", ["P4"])), sobre_algo="sobre algo" in esc["lugar_paciente"])


def revisar(esc, respuesta, arbol_g, version=2, ahora=None):
    """Chequeos de una propuesta (texto con JSON o dict). `ahora` es el escenario vigente al llegar la respuesta
    (mismo formato que `esc`); con él, la versión 2 marca lo vencido. Devuelve (chequeos, propuesta)."""
    from depto import arbol as ar
    d = respuesta if isinstance(respuesta, dict) else bg.extraer_json(respuesta)
    if d is None:
        return [("rechazo", "sin_json", "La respuesta no trae JSON: sigue solo el protocolo.")], None
    c, out = _campos(esc), []
    vec = {bg.norm(k): {bg.norm(x) for x in v} for k, v in ar._vecinas(arbol_g).items()}
    lugar = d.get("lugar_rcp") or {}
    accion, zona = bg.norm(lugar.get("accion", "")), str(lugar.get("zona", "ninguna")).strip().lower()
    if accion not in ACCIONES:
        out.append(("rechazo", "accion", f"Acción «{lugar.get('accion')}» desconocida."))
    elif accion == "trasladar" and zona in ("ninguna", "") and version >= 2:
        out.append(("rechazo", "accion", "Trasladar sin decir a qué zona."))
    elif accion == "quedarse" and c["sobre_algo"]:
        out.append(("rechazo", "accion", "Quedarse sobre el mueble: la RCP pide superficie firme. Se mantiene "
                                             "«bájenlo al piso» del protocolo."))
    else:
        out.append(("ok", "accion", f"Acción «{accion}» compatible con un paciente "
                                    + ("sobre un mueble." if c["sobre_algo"] else "en el piso.")))
    z = esc["zonas"].get(zona)
    if zona not in ("ninguna", "") and z is None:
        out.append(("rechazo", "zona", f"La zona «{zona}» no existe en la memoria."))
    elif z is not None:
        misma = bg.norm(z["pieza"]) == c["pieza"]
        chica = z.get("espacio_justo") or z["largo_m"] < ZONA_MIN_M[0] - 0.01 or z["ancho_m"] < ZONA_MIN_M[1] - 0.01
        if z["planta"] != c["planta"]:
            out.append(("rechazo", "zona", f"{zona} está en la planta {z['planta']}: no hay conexión observada."))
        elif not misma:
            # cargar al paciente entre piezas pausa las compresiones: la demo solo avisaba
            out.append(("rechazo" if version >= 2 else "aviso", "zona",
                        f"{zona} está en {z['pieza']}, otra pieza: llevar al paciente pausa las compresiones."))
        else:
            out.append(("aviso" if chica else "ok", "zona",
                        f"{zona} está en la misma pieza, {z['largo_m']:.2f} × {z['ancho_m']:.2f} m"
                        + (" (bajo el mínimo de 2,00 × 1,30 m)." if chica else ".")))
    r = [bg.norm(x) for x in d.get("ruta_dea") or [] if isinstance(x, str)]
    trae = esc["plan"]["roles"].get("trae_dea")
    pieza_dea = bg.norm((esc.get("dea") or {}).get("pieza", ""))
    if not r:
        out.append(("aviso", "ruta", "No propuso ruta para el DEA: vale la del protocolo."))
    elif any(b not in vec.get(a, set()) for a, b in zip(r, r[1:])):
        malos = [f"{a}→{b}" for a, b in zip(r, r[1:]) if b not in vec.get(a, set())]
        out.append(("rechazo", "ruta", f"Ruta del DEA con pasos sin conexión observada: {', '.join(malos)}."))
    elif not trae:
        out.append(("aviso", "ruta", "El protocolo no asignó a nadie el DEA: la ruta no se usa."))
    elif version >= 2 and pieza_dea in r and not any(
            len(set(r[:i + 1])) == i + 1 and len(set(r[i:])) == len(r) - i
            for i, p in enumerate(r) if p == pieza_dea):
        # la ida hasta el DEA y la vuelta hasta el paciente pueden compartir piezas; dentro de cada tramo, no
        out.append(("rechazo", "ruta", "La ruta del DEA vuelve sobre sus pasos sin motivo."))
    elif pieza_dea not in r or r[-1] != c["pieza"]:
        out.append(("rechazo" if version >= 2 else "aviso", "ruta",
                    "La ruta del DEA no pasa por el DEA o no termina donde está el paciente."))
    elif r[0] not in (bg.norm(esc.get("piezas", {}).get(trae, "")), pieza_dea):
        out.append(("aviso", "ruta", "La ruta del DEA no parte donde está quien lo trae."))
    else:
        out.append(("ok", "ruta", f"Ruta del DEA válida: {' → '.join(d['ruta_dea'])}."))
    rol_de = {quien: rol for rol, quien in esc["plan"]["roles"].items()}
    mensajes = [m for m in d.get("mensajes") or [] if isinstance(m, dict)]
    if version >= 3:
        ruta_ok = d.get("ruta_dea") if out[-1][:2] == ("ok", "ruta") else None
        libres = sum(1 for m in mensajes if m.get("texto") and not m.get("accion"))
        if libres:
            out.append(("rechazo", "mensaje", f"{libres} mensaje(s) en texto libre: no se muestran."))
        for m in mensajes:
            if m.get("accion"):
                estado, texto = redactar(esc, m, ruta_ok)
                out.append((estado, "mensaje", texto))
        mensajes = []
    for m in mensajes:
        para = str(m.get("para"))
        if para in c["viejos"]:
            out.append(("rechazo", "mensaje", f"Mensaje a {para}, cuya posición es vieja: no se le asigna nada."))
        elif para not in rol_de and para not in ("todos", esc.get("paciente", "P1")):
            out.append(("aviso", "mensaje", f"Mensaje a {para}, que no tiene rol del protocolo."))
        elif version >= 2:
            roles = [rol_de[para]] if para in rol_de else list(rol_de.values())
            motivos = sorted({x for rol in roles for x in revisar_mensaje(m.get("texto", ""), rol)})
            if motivos:
                out.append(("rechazo", "mensaje", f"Mensaje a {para} bloqueado: {'; '.join(motivos)}."))
            else:
                out.append(("ok", "mensaje", f"Mensaje a {para} compatible con su rol."))
        else:
            out.append(("ok", "mensaje", f"Mensaje a {para}, con rol del protocolo."))
    if version >= 2 and ahora is not None:
        out += vigencia(esc, ahora, d)
    return out, d


def vigencia(esc, ahora, d):
    """Qué partes de la propuesta preparan algo que ya pasó entre el estado leído (`esc`) y el de ahora. `ahora`
    trae lugar_paciente, plan y los hechos dea_recogido y dea_llego."""
    out = []
    accion = bg.norm((d.get("lugar_rcp") or {}).get("accion", ""))
    en_piso = "sobre algo" not in ahora["lugar_paciente"]
    if accion in ("bajar_al_piso", "trasladar") and en_piso and "sobre algo" in esc["lugar_paciente"]:
        out.append(("vencido", "accion", "El paciente ya está en el piso: la acción propuesta ya no aplica."))
    roles = esc["plan"]["roles"]
    if roles != ahora["plan"]["roles"]:
        out.append(("vencido", "mensaje", "El protocolo cambió los roles después de la lectura: los mensajes no "
                                          "se muestran."))
    elif ahora.get("dea_llego"):
        for m in d.get("mensajes") or []:
            if isinstance(m, dict) and str(m.get("para")) == roles.get("trae_dea"):
                out.append(("vencido", "mensaje", f"{m.get('para')} ya llegó con el DEA: su mensaje se escribió "
                                                   "para antes."))
    if d.get("ruta_dea") and (ahora.get("dea_recogido") or ahora.get("dea_llego")):
        out.append(("vencido", "ruta", "El DEA ya se recogió: la ruta propuesta no se muestra."))
    return out


def bloquea(chequeos, parte=None):
    """True si la propuesta (o su parte: accion, zona, ruta, mensaje) tiene un rechazo o algo vencido."""
    return any(e in ("rechazo", "vencido") and (parte is None or cod == parte) for e, cod, _ in chequeos)
