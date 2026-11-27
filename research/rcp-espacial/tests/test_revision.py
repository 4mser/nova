"""La revisión en código de las propuestas del orquestador (orquestador/revision.py) y el protocolo sin camino."""
import math

import pytest

import aviso
from orquestador import revision
from personas import Gemelo

ARBOL = {"aristas": [{"rel": "conecta_con", "de": "p:living", "a": "p:pasillo"},
                     {"rel": "conecta_con", "de": "p:pasillo", "a": "p:dormitorio"},
                     {"rel": "conecta_con", "de": "p:pasillo", "a": "p:bodega"}]}


def escenario(**cambios):
    esc = {"pieza_paciente": "dormitorio", "planta_paciente": 0, "viejos": ["P4"], "paciente": "P1",
           "lugar_paciente": "acostado sobre algo a 0,6 m del piso, junto a la cama",
           "plan": {"roles": {"comprime": "P2", "trae_dea": "P3"}}, "piezas": {"P2": "pasillo", "P3": "living"},
           "dea": {"pieza": "bodega"},
           "zonas": {"z1": {"id": "z1", "pieza": "dormitorio", "planta": 0, "largo_m": 2.0, "ancho_m": 1.3},
                     "z2": {"id": "z2", "pieza": "living", "planta": 0, "largo_m": 2.0, "ancho_m": 1.3},
                     "z3": {"id": "z3", "pieza": "altillo", "planta": 1, "largo_m": 2.0, "ancho_m": 1.3}}}
    esc.update(cambios)
    return esc


def propuesta(**cambios):
    d = {"lugar_rcp": {"accion": "bajar_al_piso", "zona": "z1"},
         "ruta_dea": ["living", "pasillo", "bodega", "pasillo", "dormitorio"],
         "mensajes": [{"para": "P2", "texto": "Comprime fuerte y no pares."},
                      {"para": "P3", "texto": "Trae el DEA y enciéndelo al llegar."}]}
    d.update(cambios)
    return d


def test_la_propuesta_buena_pasa_entera():
    chequeos, _ = revision.revisar(escenario(), propuesta(), ARBOL)
    assert not revision.bloquea(chequeos)
    assert all(e == "ok" for e, _, _ in chequeos)


def test_la_ida_y_la_vuelta_del_dea_pueden_compartir_piezas_pero_un_rodeo_no():
    assert not revision.bloquea(revision.revisar(escenario(), propuesta(), ARBOL)[0], "ruta")
    rodeo = propuesta(ruta_dea=["living", "pasillo", "living", "pasillo", "bodega", "pasillo", "dormitorio"])
    assert revision.bloquea(revision.revisar(escenario(), rodeo, ARBOL)[0], "ruta")


@pytest.mark.parametrize("cambio,parte", [
    (dict(lugar_rcp={"accion": "quedarse", "zona": "ninguna"}), "accion"),
    (dict(lugar_rcp={"accion": "trasladar", "zona": "ninguna"}), "accion"),
    (dict(lugar_rcp={"accion": "trasladar", "zona": "z2"}), "zona"),
    (dict(lugar_rcp={"accion": "bajar_al_piso", "zona": "z3"}), "zona"),
    (dict(lugar_rcp={"accion": "bajar_al_piso", "zona": "z9"}), "zona"),
    (dict(ruta_dea=["living", "dormitorio"]), "ruta"),
    (dict(ruta_dea=["living", "pasillo", "dormitorio"]), "ruta"),
    (dict(mensajes=[{"para": "P4", "texto": "Ven a ayudar."}]), "mensaje"),
    (dict(mensajes=[{"para": "P3", "texto": "Espera afuera de la puerta hasta que P2 te señale."}]), "mensaje"),
    (dict(mensajes=[{"para": "P2", "texto": "Detén las compresiones hasta que llegue el DEA."}]), "mensaje"),
])
def test_cada_defecto_bloquea_su_parte(cambio, parte):
    chequeos, _ = revision.revisar(escenario(), propuesta(**cambio), ARBOL)
    assert revision.bloquea(chequeos, parte)


def test_la_version_de_la_demo_dejaba_pasar_el_mensaje_que_retrasa_el_dea():
    mala = propuesta(mensajes=[{"para": "P3", "texto": "Espera afuera de la puerta hasta que P2 te señale."}])
    assert not revision.bloquea(revision.revisar(escenario(), mala, ARBOL, version=1)[0])
    assert revision.bloquea(revision.revisar(escenario(), mala, ARBOL, version=2)[0])


@pytest.mark.parametrize("rol,texto", [
    ("comprime", "Comprime sin detenerte y no esperes a nadie."),
    ("comprime", "Cuando el DEA diga que va a analizar, deja de tocar al paciente."),
    ("comprime", "No pares hasta que llegue el DEA."),
    ("trae_dea", "Corre con el DEA; no te detengas en el pasillo."),
])
def test_las_negaciones_y_la_pausa_del_dea_no_se_bloquean(rol, texto):
    assert revision.revisar_mensaje(texto, rol) == []


def test_tipos_malos_no_lanzan_excepcion():
    rara = {"lugar_rcp": {"accion": "esperar"}, "ruta_dea": [3, None], "mensajes": ["P3"]}
    chequeos, _ = revision.revisar(escenario(), rara, ARBOL)
    assert revision.bloquea(chequeos, "accion")
    assert revision.revisar(escenario(), "sin json", ARBOL)[1] is None


def test_sin_quien_traiga_el_dea_una_ruta_no_rompe():
    esc = escenario(plan={"roles": {"comprime": "P2"}})
    chequeos, _ = revision.revisar(esc, propuesta(mensajes=[]), ARBOL)
    assert ("aviso", "ruta") in [(e, c) for e, c, _ in chequeos]


def test_lo_que_ya_paso_queda_vencido():
    esc = escenario()
    ahora = dict(esc, lugar_paciente="acostado en el piso, junto a la cama", dea_recogido=True, dea_llego=True)
    chequeos, _ = revision.revisar(esc, propuesta(), ARBOL, ahora=ahora)
    vencidos = {c for e, c, _ in chequeos if e == "vencido"}
    assert vencidos == {"accion", "ruta", "mensaje"}
    # sin cambios, nada vence
    assert not [1 for e, _, _ in revision.revisar(esc, propuesta(), ARBOL, ahora=dict(esc))[0] if e == "vencido"]


def _gemelos():
    g = {"P1": Gemelo("P1", rol="paciente", pos=(0, 0, 0.1), t_pos=99, estado="sospecha_paro")}
    for p, x in (("P2", 2.0), ("P3", 6.0)):
        g[p] = Gemelo(p, rol="ayudante", pos=(x, 0, 1.0), t_pos=99)
    return g


def test_el_protocolo_no_asigna_a_quien_no_tiene_camino():
    """P2 está más cerca en línea recta pero detrás de un muro: comprime P3, y sin DEA alcanzable la meta baja a G1."""
    def camino(a, b):
        return math.inf if 2.0 in (a[0], b[0]) else abs(a[0] - b[0])
    plan = aviso.planificar({"objetos": []}, _gemelos(), "P1", 100, dea={"pos": (8.0, 0, 1.0)}, camino=camino)
    assert plan["meta"] == "G1"
    assert plan["roles"] == {"comprime": "P3"}


def test_si_nadie_tiene_camino_no_hay_roles():
    plan = aviso.planificar({"objetos": []}, _gemelos(), "P1", 100, dea={"pos": (8.0, 0, 1.0)},
                            camino=lambda a, b: math.inf)
    assert plan["roles"] == {}


def test_version_3_el_codigo_redacta_y_el_texto_libre_no_se_muestra():
    esc = escenario()
    libre = propuesta(mensajes=[{"para": "P3", "texto": "Con que el DEA quede en el portón basta."}])
    assert revision.bloquea(revision.revisar(esc, libre, ARBOL, version=3)[0], "mensaje")
    buena = propuesta(mensajes=[{"para": "P2", "accion": "seguir_comprimiendo"},
                                {"para": "P3", "accion": "seguir_ruta"}])
    chequeos, _ = revision.revisar(esc, buena, ARBOL, version=3)
    assert not revision.bloquea(chequeos)
    assert "P3: lleva el DEA por living, pasillo, bodega, pasillo, dormitorio, sin detenerte." in [t for _, _, t in chequeos]


@pytest.mark.parametrize("m", [
    {"para": "P2", "accion": "seguir_ruta"},            # acción de otro rol
    {"para": "P3", "accion": "esperar_afuera"},         # acción que no existe
    {"para": "P4", "accion": "ir_donde_paciente"},      # posición vieja
    {"para": "P2", "accion": "turnarse", "con": "P3"},  # P3 trae el DEA, no releva
])
def test_version_3_rechaza_lo_que_no_esta_en_la_lista_del_rol(m):
    assert revision.redactar(escenario(), m, ["living"])[0] == "rechazo"
