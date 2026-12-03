"""El código revisa lo que propone el orquestador antes de mostrarlo (orquestador/demo.py: validar)."""
import json

from orquestador import demo


def _g():
    piezas = ["dormitorio 1", "pieza 4", "pieza 2", "pieza 1", "cocina 2"]
    aristas = [{"de": f"p:{a}", "a": f"p:{b}", "rel": "conecta_con"} for a, b in zip(piezas, piezas[1:])]
    return {"nodos": [], "aristas": aristas}


ESC = {
    "lugar_paciente": "acostado sobre algo a 0,6 m del piso, a 0,0 m de la cama",
    "zonas": {"z3": {"id": "z3", "pieza": "dormitorio 1", "planta": 0, "largo_m": 1.8, "ancho_m": 1.1,
                     "espacio_justo": True},
              "z9": {"id": "z9", "pieza": "dormitorio 3", "planta": 1, "largo_m": 2.0, "ancho_m": 1.3}},
    "plan": {"roles": {"comprime": "P2", "trae_dea": "P3"}},
    "rutas_piezas": {"P3": ["cocina 2", "pieza 1", "pieza 2", "pieza 4", "dormitorio 1"]},
    "dea": {"pieza": "pieza 1"},
}


def _r(**k):
    base = {"lugar_rcp": {"accion": "bajar_al_piso", "zona": "z3", "motivo": "x"},
            "ruta_dea": ["cocina 2", "pieza 1", "pieza 2", "pieza 4", "dormitorio 1"],
            "mensajes": [{"para": "P3", "texto": "x"}], "riesgos": []}
    base.update(k)
    return "<think>...</think>" + json.dumps(base, ensure_ascii=False)


def estados(resp):
    return [e for e, _ in demo.validar(ESC, resp, _g())[0]]


def test_decision_buena_pasa_con_aviso_de_espacio_justo():
    assert estados(_r()) == ["ok", "aviso", "ok", "ok"]


def test_rechaza_quedarse_en_la_cama_zona_de_otra_planta_y_ruta_inventada():
    assert estados(_r(lugar_rcp={"accion": "quedarse", "zona": "ninguna"}))[0] == "rechazo"
    assert "rechazo" in estados(_r(lugar_rcp={"accion": "trasladar", "zona": "z9"}))
    assert "rechazo" in estados(_r(lugar_rcp={"accion": "trasladar", "zona": "z77"}))
    assert "rechazo" in estados(_r(ruta_dea=["cocina 2", "pieza 4", "dormitorio 1"]))


def test_rechaza_mensaje_a_quien_tiene_posicion_vieja_y_respuesta_sin_json():
    assert "rechazo" in estados(_r(mensajes=[{"para": "P4", "texto": "ven"}]))
    assert estados("no sé qué hacer") == ["rechazo"]
