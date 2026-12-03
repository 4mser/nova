"""Generador de problemas y aviso (estructura de ContextMatters, en código, sin LLM).
El sistema actúa en el momento con los colaboradores que están ahí: no avisa a servicios de emergencia
(decisión de Benja, 26-11). Los textos clínicos son de partida y hay que revisarlos con un médico."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aviso as av  # noqa: E402
import personas as pe  # noqa: E402

MUNDO = {
    "superficies": [{"id": "o1", "nombre": "piso", "categoria": "suelo", "centro": [0.0, 2.0, 0.0]},
                    {"id": "o4", "nombre": "mesa", "categoria": "elevado", "centro": [-0.5, 1.6, 0.71]}],
    "objetos": [{"id": "o7", "nombre": "refrigerador", "categoria": "otro", "centro": [-0.7, 4.8, 1.07]}],
    "candidatos_rcp": [],
}
DEA = {"id": "dea", "pos": (-1.2, 0.2, 0.9)}


def gemelos(*personas, ahora=100.0):
    out = {}
    for trip, pos, rol, postura in personas:
        g = pe.Gemelo(trip)
        g.rol = rol
        if pos is not None:
            g.pos, g.t_pos, g.pos_fuente, g.postura = tuple(pos), ahora, "simulado", postura
        out[trip] = g
    out["P1"].estado = "sospecha_paro"
    return out


def test_el_mas_cercano_comprime_y_el_otro_trae_el_dea():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G0"
    assert r["roles"] == {"comprime": "A", "trae_dea": "B"}
    assert r["tiempos_s"]["llega_quien_comprime"] < 2.0
    assert r["tiempos_s"]["llega_dea"] < 8.0


def test_un_solo_ayudante_comprime_y_sabe_que_los_demas_ya_fueron_avisados():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G1" and r["roles"] == {"comprime": "A"}
    assert any("G0" in x for x in r["relajaciones"])
    assert "colaboradores" in r["instrucciones"][0]["texto"]


def test_sin_dea_conocido_relaja_a_g1():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=None)
    assert r["meta"] == "G1" and r["roles"] == {"comprime": "A", "releva": "B"}


def test_sin_ayudantes_ubicados_queda_el_aviso_general():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("B", None, "ayudante", None))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G2" and r["roles"] == {}
    assert any(a["destino"] == "voz" for a in r["avisos"])


def test_sin_posicion_del_paciente_hay_que_buscarlo():
    g = gemelos(("P1", None, "paciente", None), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G3"
    assert any("busquen" in a["texto"].lower() for a in r["avisos"])


def test_posicion_vieja_no_cuenta():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    g["A"].t_pos = 90.0                                       # 10 s sin verlo
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["roles"]["comprime"] == "B"


def test_al_paciente_no_se_le_da_un_rol():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert "P1" not in r["roles"].values()
    assert all(i["para"] != "P1" for i in r["instrucciones"])


def test_no_se_avisa_a_servicios_de_emergencia_y_cada_colaborador_tiene_su_instruccion():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    todo = " ".join([a["texto"] for a in r["avisos"]] + [i["texto"] for i in r["instrucciones"]] + [r["problema"]])
    assert "131" not in todo and not any(a["destino"] == "131" for a in r["avisos"])
    textos = {i["para"]: i["texto"] for i in r["instrucciones"]}
    assert "respira" in textos["A"] and "0,7 m" in textos["A"]     # primero se confirma; distancia en metros
    assert "DEA" in textos["B"]


def test_notife_difunde_un_mensaje_corto_con_el_lugar_en_todas_las_metas():
    """Notife (SIE) baja de la central a todos los celulares cercanos, sin internet: un solo sentido, sin
    destinatario. El mensaje tiene que ser corto y decir dónde."""
    casos = [gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie")),
             gemelos(("P1", None, "paciente", None), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))]
    for g in casos:
        r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
        n = [a for a in r["avisos"] if a["destino"] == "notife"]
        assert len(n) == 1 and n[0]["simulado"] and n[0]["sentido"] == "difusion"
        assert len(n[0]["texto"]) <= av.NOTIFE_MAX
        assert "P1" in n[0]["texto"] and "131" not in n[0]["texto"]
    assert "piso" in [a for a in av.planificar(MUNDO, casos[0], "P1", 100.0, DEA)["avisos"]
                      if a["destino"] == "notife"][0]["texto"]


def test_problema_pddl_con_objetos_y_meta():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    prob = av.generar_problema(MUNDO, g, "P1", ahora=100.0, dea=DEA, meta="G0")
    assert "(:objects" in prob["pddl"] and "p1 - paciente" in prob["pddl"] and "a - ayudante" in prob["pddl"]
    assert "(comprimiendo p1)" in prob["pddl"] and "(dea-junto p1)" in prob["pddl"]
    assert "131" not in prob["pddl"] and "131" not in av.DOMINIO_PDDL


def test_con_tres_el_tercero_releva():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"), ("C", (2.0, 4.0, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["roles"] == {"comprime": "A", "trae_dea": "B", "releva": "C"}
    assert any(i["para"] == "C" and "turn" in i["texto"] for i in r["instrucciones"])


def test_notife_corta_el_lugar_y_no_la_accion():
    mundo = dict(MUNDO, objetos=[{"id": "o7", "nombre": "x" * 200, "categoria": "otro", "centro": [1.2, 3.1, 0.5]}],
                 superficies=[])
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    n = [a for a in av.planificar(mundo, g, "P1", 100.0, DEA)["avisos"] if a["destino"] == "notife"][0]["texto"]
    assert len(n) <= av.NOTIFE_MAX and n.endswith("ven ahora.") and n.isascii()


def test_paciente_quieto_unos_segundos_sin_ver_sigue_ubicado():
    """Un paciente colapsado casi no se mueve: si la cámara lo pierde unos segundos (alguien lo tapa al
    arrodillarse), su última posición sigue sirviendo. A los ayudantes se les exige posición de menos de 5 s."""
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    g["P1"].t_pos = 100.0 - 20.0
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G1"


def test_posicion_vieja_del_paciente_se_dice_como_vieja():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    g["P1"].t_pos = 100.0 - 90.0
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G3"
    assert all("hace 90 s" in a["texto"] for a in r["avisos"] if a["destino"] in ("notife", "voz", "contactos"))


def test_ayudante_con_sus_propios_signos_en_aviso_no_recibe_rol():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    g["A"].estado = "aviso"
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert "A" not in r["roles"].values() and r["roles"]["comprime"] == "B"


def test_paciente_sin_gemelo_no_cae():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    r = av.planificar(MUNDO, g, "P9", ahora=100.0, dea=DEA)
    assert r["meta"] == "G3" and r["roles"] == {}


def test_ids_raros_no_rompen_el_pddl():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("a (1);x", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("p1", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    pddl = av.generar_problema(MUNDO, g, "P1", ahora=100.0, dea=DEA, meta="G0")["pddl"]
    objetos = pddl.split("(:objects")[1].split(")")[0]
    assert ";" not in objetos and "(" not in objetos
    nombres = [t for t in objetos.split() if t not in ("-", "paciente", "ayudante", "lugar")]
    assert len(nombres) == len(set(nombres)), "dos personas quedaron con el mismo nombre en el PDDL"


# --- sin_dato no es una alerta del colaborador ---
def test_colaborador_sin_dato_de_reloj_puede_ayudar_si_esta_ubicado():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    g["A"].estado = "sin_dato"
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["roles"] == {"comprime": "A"}


# --- identidad dudosa y aviso a mano ---
def test_identidad_dudosa_del_paciente_cuenta_como_posicion_vieja():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    g["P1"].pos_ligada = False
    g["P1"].t_pos = 100.0 - 4.0
    r = av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)
    assert r["meta"] == "G3"
    assert all("hace 4 s" in a["texto"] for a in r["avisos"] if a["destino"] in ("notife", "voz", "contactos"))


def test_identidad_dudosa_de_un_ayudante_lo_deja_sin_rol():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    g["A"].pos_ligada = False
    assert av.planificar(MUNDO, g, "P1", ahora=100.0, dea=DEA)["roles"]["comprime"] == "B"


def test_aviso_a_mano_da_el_mismo_plan_que_la_perdida_de_pulso():
    def armar(activar):
        m = pe.Monitor()
        for trip, x, y in (("P1", 1.0, 3.0), ("A", 1.5, 3.5), ("B", -1.0, 0.0)):
            m.procesar({"tipo": "posicion", "trip": trip, "pos": [x, y, 0.0], "t": 100_000}, ahora=100.0)
        m.gemelos["P1"].rol = "paciente"
        activar(m)
        return av.planificar(MUNDO, m.gemelos, "P1", ahora=100.0, dea=DEA)
    a_mano = armar(lambda m: m.activar_a_mano("P1", ahora=100.0, quien="A"))
    pulso = armar(lambda m: m.procesar({"tipo": "evento", "trip": "P1", "evento": "perdida_pulso",
                                        "calidad": 0.9, "t": 100_000}, ahora=100.0))
    assert a_mano["meta"] == pulso["meta"] == "G0"
    assert a_mano["roles"] == pulso["roles"] and a_mano["tiempos_s"] == pulso["tiempos_s"]


# --- referencias que se entienden ---
def obj(nombre, centro, dims=None, hmax=None, hmin=None, cat="otro"):
    o = {"nombre": nombre, "categoria": cat, "centro": list(centro)}
    if dims:
        o["dims_m"] = list(dims)
    if hmax is not None:
        o["altura_max_m"] = hmax
    if hmin is not None:
        o["altura_min_m"] = hmin
    return o


def test_referencia_prefiere_lo_grande_a_la_altura_de_la_vista():
    mundo = {"objetos": [obj("libro", (0.2, 0.0, 0.75), (0.2, 0.15, 0.03), 0.77, 0.73),
                         obj("lampara", (0.4, 0.0, 2.3), (0.6, 0.6, 0.3), 2.4, 2.2),
                         obj("mesa", (2.0, 0.0, 0.4), (1.2, 0.8, 0.75), 0.75, 0.0, "elevado")]}
    assert av.referencia(mundo, (0.0, 0.0, 0.0)) == "a 2,0 m de la mesa"


def test_referencia_sin_candidato_bueno_vuelve_al_mas_cercano():
    mundo = {"objetos": [obj("libro", (0.2, 0.0, 0.75), (0.2, 0.15, 0.03), 0.77, 0.73),
                         obj("florero", (3.0, 0.0, 0.8), (0.2, 0.2, 0.3), 0.95, 0.65)]}
    assert av.referencia(mundo, (0.0, 0.0, 0.0)) == "a 0,2 m del libro"


def test_referencia_ignora_lo_que_esta_sobre_otro_objeto():
    mundo = {"objetos": [obj("mesa", (1.4, 0.0, 0.4), (1.0, 1.0, 0.75), 0.75, 0.0, "elevado"),
                         obj("televisor", (1.0, 0.0, 1.0), (0.9, 0.1, 0.5), 1.25, 0.75),
                         obj("refrigerador", (3.0, 0.0, 0.9), (0.7, 0.7, 1.8), 1.8, 0.0)]}
    assert av.referencia(mundo, (1.0, 0.1, 0.0)) == "a 0,4 m de la mesa"


def test_referencia_sin_dims_ni_alturas_sigue_funcionando():
    assert av.referencia(MUNDO, (0.0, 1.5, 0.0)) == "a 0,5 m de la mesa"
    assert av.referencia({}, (0, 0, 0)) == "en la pieza escaneada"


def test_con_articulo():
    assert av.con_articulo("mesa") == "la mesa"
    assert av.con_articulo("libro") == "el libro"
    assert av.con_articulo("lampara") == "la lámpara"
    assert av.con_articulo("refrigerador") == "el refrigerador"
    assert av.con_articulo("silla") == "la silla"
    assert av.con_articulo("sofa") == "el sofá"
    assert av.con_articulo("cosa rara") == "cosa rara"


def test_con_articulo_cubre_todos_los_nombres_del_mundo():
    import estado_mundo as em
    for nombre in set(em.ES.values()):
        assert av.con_articulo(nombre).split()[0] in ("el", "la", "los", "las"), nombre


def test_notife_sigue_en_ascii_con_tildes_en_la_referencia():
    mundo = {"objetos": [obj("lampara", (1.2, 3.1, 0.5), (0.6, 0.6, 0.6), 0.9, 0.2)]}
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"))
    avisos = av.planificar(mundo, g, "P1", 100.0, DEA)["avisos"]
    n = [a for a in avisos if a["destino"] == "notife"][0]["texto"]
    assert n.isascii() and "lampara" in n
    assert "lámpara" in [a for a in avisos if a["destino"] == "contactos"][0]["texto"]


# --- caminos ---
def test_camino_opcional_cambia_las_distancias_y_sin_el_todo_sigue_igual():
    g = gemelos(("P1", (1.0, 3.0, 0.1), "paciente", "acostado"), ("A", (1.5, 3.5, 0.0), "ayudante", "de pie"),
                ("B", (-1.0, 0.0, 0.0), "ayudante", "de pie"))
    base = av.planificar(MUNDO, g, "P1", 100.0, DEA)
    assert av.planificar(MUNDO, g, "P1", 100.0, DEA, camino=None) == base
    doble = av.planificar(MUNDO, g, "P1", 100.0, DEA, camino=lambda a, b: 2 * av._dist(a, b))
    assert doble["roles"] == base["roles"]
    assert doble["tiempos_s"]["llega_quien_comprime"] > base["tiempos_s"]["llega_quien_comprime"] * 1.9
    prob = av.generar_problema(MUNDO, g, "P1", 100.0, DEA, "G0", camino=lambda a, b: 10.0)
    assert "10,0 m" in prob["pddl"] and av.resolver(prob, camino=lambda a, b: 10.0)["roles"]


def test_referencia_no_usa_un_objeto_apoyado_en_la_orilla_de_la_mesa():
    """Foto 1: el libro está sobre la mesa pero con su centro 0,54 m del centro de ella, más allá de la mitad de su
    lado (0,45 m). El grafo lo pone «sobre» la mesa (holgura de 10 cm); la referencia tiene que verlo igual."""
    mesa = dict(id="o4", nombre="mesa", categoria="elevado", centro=[-0.5, 1.6, 0.7], dims_m=[0.9, 0.7, 0.7],
                altura_min_m=0.19, altura_max_m=0.75)
    libro = dict(id="o8", nombre="libro", categoria="otro", centro=[-0.3, 2.1, 0.8], dims_m=[0.3, 0.7, 0.1],
                 altura_min_m=0.74, altura_max_m=0.84)
    mundo = dict(superficies=[mesa], objetos=[libro])
    assert "de la mesa" in av.referencia(mundo, (0.0, 2.4, 0.1)), av.referencia(mundo, (0.0, 2.4, 0.1))


def test_confirmar_identidad_no_revive_la_posicion_de_antes_de_la_duda():
    # la última posición antes de la duda puede ser ya de la otra persona (el cambio de identidad se nota tarde):
    # tras confirmar, solo vale una posición nueva, aunque la vieja tenga menos de FRESCURA_S
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "A", "pos": [1.0, 1.0, 0.0], "t": 10000, "fuente": "video"})
    m.identidad_dudosa("A", ahora=11.0)
    m.confirmar_identidad("A", ahora=12.0)
    g = m.gemelos["A"]
    assert g.pos_ligada and not av._fresco(g, 13.0)
    m.procesar({"tipo": "posicion", "trip": "A", "pos": [5.0, 1.0, 0.0], "t": 14000, "fuente": "video"})
    assert av._fresco(g, 15.0) and g.pos == (5.0, 1.0, 0.0)


def test_confirmar_sin_hora_no_deja_al_colaborador_fuera_para_siempre():
    # ahora=None usa el reloj del sistema; los mensajes traen su propio t: no se comparan entre sí
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "A", "pos": [1.0, 1.0, 0.0], "t": 10000, "fuente": "video"})
    m.identidad_dudosa("A")
    m.confirmar_identidad("A")
    g = m.gemelos["A"]
    assert not av._fresco(g, 11.0)
    m.procesar({"tipo": "posicion", "trip": "A", "pos": [2.0, 1.0, 0.0], "t": 12000, "fuente": "video"})
    assert av._fresco(g, 13.0)
