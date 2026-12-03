"""Monitor de los gemelos: las reglas de MonitorSalud de NOVA más el evento de pérdida de pulso."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import personas as pe  # noqa: E402


def med(trip, sensor, valor, t, calidad=1.0, unidad=None):
    u = unidad or {"pulso": "lpm", "spo2": "%", "fr": "rpm", "temp": "C"}[sensor]
    return {"v": 1, "tipo": "medicion", "est": "reloj-1", "t": int(t * 1000), "trip": trip, "sensor": sensor,
            "valor": valor, "unidad": u, "calidad": calidad}


def tipos(eventos):
    return [e["tipo"] for e in eventos]


def test_subir_es_inmediato_y_bajar_exige_10_s():
    m = pe.Monitor()
    assert m.procesar(med("P1", "pulso", 72, 0)) == []
    ev = m.procesar(med("P1", "pulso", 150, 1))
    assert tipos(ev) == ["alerta"] and ev[0]["nivel"] == "aviso"
    assert m.procesar(med("P1", "pulso", 80, 2)) == []          # todavía no baja
    assert m.gemelos["P1"].nivel["pulso"] == "aviso"
    assert m.procesar(med("P1", "pulso", 80, 11.5)) == []       # 9,5 s: tampoco
    ev = m.procesar(med("P1", "pulso", 80, 12))                 # 10 s seguidos: baja
    assert tipos(ev) == ["vuelta_normal"] and m.gemelos["P1"].nivel["pulso"] == "normal"


def test_umbral_atencion_y_aviso_como_nova():
    m = pe.Monitor()
    assert m.procesar(med("P1", "spo2", 94, 0))[0]["nivel"] == "atencion"   # NOVA compara con <=
    assert m.procesar(med("P2", "spo2", 89, 0))[0]["nivel"] == "aviso"
    assert m.procesar(med("P3", "pulso", 45, 0))[0]["nivel"] == "atencion"


def test_calidad_baja_no_alerta():
    m = pe.Monitor()
    assert m.procesar(med("P1", "pulso", 160, 0, calidad=0.3)) == []
    assert m.gemelos["P1"].nivel.get("pulso", "sin_dato") == "sin_dato"


def test_pulso_cero_se_descarta_como_en_nova():
    """El contrato acepta 20-250 lpm: un 0 se descarta. Por eso la pérdida de pulso llega como evento."""
    m = pe.Monitor()
    assert m.procesar(med("P1", "pulso", 0, 0)) == []
    assert m.descartados == 1


def test_perdida_de_pulso_dispara_sospecha_de_paro_al_instante():
    m = pe.Monitor()
    m.procesar(med("P1", "pulso", 70, 0))
    ev = m.procesar({"v": 1, "tipo": "evento", "est": "reloj-1", "t": 5000, "trip": "P1",
                     "evento": "perdida_pulso", "calidad": 0.9})
    assert tipos(ev) == ["sospecha_paro"]
    assert m.gemelos["P1"].estado == "sospecha_paro"
    # con mal contacto no se dispara: puede ser el reloj suelto
    m2 = pe.Monitor()
    assert m2.procesar({"v": 1, "tipo": "evento", "t": 5000, "trip": "P1", "evento": "perdida_pulso",
                        "calidad": 0.2}) == []


def test_sensor_que_calla_120_s_pasa_a_sin_dato():
    m = pe.Monitor()
    m.procesar(med("P1", "pulso", 70, 0))
    assert m.revisar(119) == []
    ev = m.revisar(120)
    assert tipos(ev) == ["sin_datos"] and m.gemelos["P1"].nivel["pulso"] == "sin_dato"
    assert m.revisar(200) == []                                  # se avisa una sola vez


def test_posicion_actualiza_el_gemelo():
    m = pe.Monitor()
    m.procesar({"v": 1, "tipo": "posicion", "est": "camara-1", "t": 3000, "trip": "P2", "pos": [1.0, 2.5, 0.0],
                "marco": "piso", "fuente": "video", "incert_m": 0.3, "postura": "de pie"})
    g = m.gemelos["P2"]
    assert g.pos == (1.0, 2.5, 0.0) and g.postura == "de pie" and g.pos_fuente == "video" and g.t_pos == 3.0


def test_mensajes_raros_no_rompen_nada():
    m = pe.Monitor()
    for x in (None, "hola", {"tipo": "otro"}, {"tipo": "medicion", "trip": "P1"},
              {"tipo": "posicion", "trip": "P1", "pos": [1, 2]}, med("P1", "pulso", 70, 0, unidad="bpm")):
        assert m.procesar(x) == []


# --- bugs confirmados: nunca lanza, NaN/inf, sin_dato, orden y relojes, descartar ---
def test_entradas_raras_nunca_lanzan():
    m = pe.Monitor()
    base = med("P1", "pulso", 72, 0)
    for t in ("abc", 10**400, float("nan"), float("inf"), [1]):
        assert m.procesar({**base, "t": t}) == []
    assert m.procesar({**base, "valor": 10**400}) == []
    assert m.procesar({**base, "valor": "x"}) == []
    assert m.procesar({"tipo": "posicion", "trip": "P1", "pos": 5}) == []
    assert m.procesar({"tipo": "posicion", "trip": "P1", "pos": [1, 2, 3], "t": 1, "postura": 3}) == []


def test_nan_e_inf_se_descartan():
    m = pe.Monitor()
    nan, inf = float("nan"), float("inf")
    assert m.procesar(med("P1", "pulso", 160, 0, calidad=nan)) == []
    assert m.procesar(med("P1", "pulso", nan, 0)) == []
    assert m.procesar({"tipo": "evento", "trip": "P1", "evento": "perdida_pulso", "calidad": nan, "t": 1000}) == []
    assert "P1" not in m.gemelos or m.gemelos["P1"].estado == "normal"
    for pos in ([nan, 0, 0], [0, inf, 0], [0, 0, -inf]):
        m.procesar({"tipo": "posicion", "trip": "P2", "pos": pos, "t": 1000})
    assert "P2" not in m.gemelos or m.gemelos["P2"].pos is None
    m.procesar({"tipo": "posicion", "trip": "P3", "pos": [0, 0, 0], "t": 1000, "incert_m": nan, "postura": 7})
    assert m.gemelos["P3"].incert_m is None and m.gemelos["P3"].postura is None


def test_sin_dato_recalcula_estado_y_vuelta_normal_despues():
    m = pe.Monitor()
    assert tipos(m.procesar(med("P1", "pulso", 150, 0))) == ["alerta"]
    assert m.gemelos["P1"].estado == "aviso"
    ev = m.revisar(200)
    assert tipos(ev) == ["sin_datos"] and m.gemelos["P1"].nivel["pulso"] == "sin_dato"
    assert m.gemelos["P1"].estado == "sin_dato"
    assert tipos(m.procesar(med("P1", "pulso", 75, 201))) == ["vuelta_normal"]
    assert m.gemelos["P1"].estado == "normal"


def test_posicion_atrasada_no_pisa_a_la_nueva():
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "P1", "pos": [1, 1, 0], "t": 5000})
    m.procesar({"tipo": "posicion", "trip": "P1", "pos": [9, 9, 0], "t": 4000})
    assert m.gemelos["P1"].pos == (1.0, 1.0, 0.0) and m.gemelos["P1"].t_pos == 5.0


def test_sin_t_y_sin_ahora_usa_el_reloj_real():
    import time
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "P1", "pos": [1, 1, 0]})
    assert abs(m.gemelos["P1"].t_pos - time.time()) < 5


def test_t_en_el_futuro_se_reemplaza_por_ahora():
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "P1", "pos": [1, 1, 0], "t": 500_000}, ahora=100.0)
    assert m.gemelos["P1"].t_pos == 100.0
    m.procesar({"tipo": "posicion", "trip": "P2", "pos": [1, 1, 0], "t": 101_000}, ahora=100.0)
    assert m.gemelos["P2"].t_pos == 101.0


def test_descartar_sospecha_de_paro():
    m = pe.Monitor()
    assert m.descartar("P1") == []
    m.procesar(med("P1", "pulso", 150, 0))
    m.procesar({"tipo": "evento", "trip": "P1", "evento": "perdida_pulso", "calidad": 0.9, "t": 1000})
    assert m.gemelos["P1"].estado == "sospecha_paro"
    ev = m.descartar("P1", ahora=7.0)
    assert ev == [dict(tipo="descartado", trip="P1", t=7.0)]
    assert m.gemelos["P1"].estado == "aviso"
    assert m.descartar("P1") == []


# --- sin dato visible ---
def test_todos_los_sensores_sin_dato_dejan_al_gemelo_en_sin_dato():
    m = pe.Monitor()
    m.procesar(med("P1", "pulso", 70, 0))
    m.procesar(med("P1", "spo2", 97, 0))
    m.revisar(200)
    g = m.gemelos["P1"]
    assert g.estado == "sin_dato" and g.resumen()["estado"] == "sin_dato"


def test_sensores_mezclados_manda_el_peor_con_dato():
    m = pe.Monitor()
    m.procesar(med("P1", "pulso", 150, 0))           # aviso
    m.procesar(med("P1", "spo2", 97, 100))           # normal, y más nuevo
    m.revisar(200)                                    # el pulso calla; spo2 sigue con dato
    g = m.gemelos["P1"]
    assert g.nivel == {"pulso": "sin_dato", "spo2": "normal"} and g.estado == "normal"
    m.procesar(med("P1", "spo2", 92, 201))           # atención
    assert g.estado == "atencion"


def test_gemelo_sin_sensores_sigue_normal():
    m = pe.Monitor()
    m.procesar({"tipo": "posicion", "trip": "P1", "pos": [0, 0, 0], "t": 1000})
    assert m.gemelos["P1"].estado == "normal"


def test_sospecha_paro_no_la_toca_el_sin_dato():
    m = pe.Monitor()
    m.procesar(med("P1", "pulso", 70, 0))
    m.procesar({"tipo": "evento", "trip": "P1", "evento": "perdida_pulso", "calidad": 0.9, "t": 1000})
    m.revisar(200)
    assert m.gemelos["P1"].estado == "sospecha_paro"
    m.descartar("P1", ahora=201)
    assert m.gemelos["P1"].estado == "sin_dato"


# --- cambio de identidad ---
def pos_msg(trip, x, t):
    return {"tipo": "posicion", "trip": trip, "pos": [x, 1.0, 0.0], "t": int(t * 1000), "fuente": "video"}


def test_identidad_dudosa_congela_la_posicion_pero_no_el_reloj():
    m = pe.Monitor()
    m.procesar(pos_msg("P1", 1.0, 10))
    ev = m.identidad_dudosa("P1", ahora=11.0)
    assert ev == [dict(tipo="identidad_dudosa", trip="P1", t=11.0)]
    assert m.identidad_dudosa("P1", ahora=12.0) == []                # ya estaba dudosa
    m.procesar(pos_msg("P1", 5.0, 12))                                # se ignora
    g = m.gemelos["P1"]
    assert g.pos == (1.0, 1.0, 0.0) and g.t_pos == 10.0 and not g.pos_ligada
    assert tipos(m.procesar(med("P1", "pulso", 150, 13))) == ["alerta"]   # el reloj sigue valiendo
    ev = m.procesar({"tipo": "evento", "trip": "P1", "evento": "perdida_pulso", "calidad": 0.9, "t": 14000})
    assert tipos(ev) == ["sospecha_paro"]


def test_confirmar_identidad_vuelve_a_aceptar_posiciones():
    m = pe.Monitor()
    m.procesar(pos_msg("P1", 1.0, 10))
    m.identidad_dudosa("P1", ahora=11.0)
    assert m.confirmar_identidad("P2") == []
    ev = m.confirmar_identidad("P1", ahora=12.0)
    assert ev == [dict(tipo="identidad_confirmada", trip="P1", t=12.0)]
    assert m.confirmar_identidad("P1", ahora=13.0) == []
    m.procesar(pos_msg("P1", 5.0, 14))
    assert m.gemelos["P1"].pos == (5.0, 1.0, 0.0) and m.gemelos["P1"].pos_ligada


# --- aviso a mano ---
def test_activar_a_mano_pone_sospecha_y_descartar_la_levanta():
    m = pe.Monitor()
    ev = m.activar_a_mano("P7", ahora=5.0, quien="A")        # el gemelo no existía
    assert ev == [dict(tipo="aviso_manual", trip="P7", quien="A", t=5.0)]
    assert m.gemelos["P7"].estado == "sospecha_paro"
    assert tipos(m.descartar("P7", ahora=6.0)) == ["descartado"]
    assert m.gemelos["P7"].estado == "normal"
