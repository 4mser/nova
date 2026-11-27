"""Banco verificable de decisiones sobre el grafo del mundo (orquestador/banco_grafo.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_depto_arbol import casa  # noqa: E402

from depto import arbol as ar  # noqa: E402
from orquestador import banco_grafo as bg  # noqa: E402


def g():
    return ar.arbol(*casa(), nombre="casa de prueba")


def test_genera_todos_los_tipos_con_su_respuesta():
    ps = bg.generar(g(), "prueba")
    tipos = {p["tipo"] for p in ps}
    assert tipos == {"zona_rcp", "ruta", "pieza_de_objeto", "contar", "junto_a", "planta"}
    zona = {p["gold"]["pieza"]: p["gold"]["aceptadas"] for p in ps if p["tipo"] == "zona_rcp"}
    assert zona == {"dormitorio 1": ["z1"], "living 1": ["z1"], "baño 1": ["ninguna"]}
    contar = [p for p in ps if p["tipo"] == "contar"]
    assert any(p["gold"]["clase"] == "chair" and p["gold"]["n"] == 2 for p in contar)
    unicas = {p["gold"]["clase"] for p in ps if p["tipo"] == "pieza_de_objeto"}
    assert "chair" not in unicas and "bed" in unicas           # solo clases que aparecen una vez
    assert len({p["id"] for p in ps}) == len(ps)


def test_verificar_zona_y_ruta():
    ps = {(p["tipo"], p["gold"].get("pieza")): p for p in bg.generar(g(), "prueba")}
    p = ps[("zona_rcp", "dormitorio 1")]
    assert bg.verificar(p, 'Pienso... la más cercana es z1.\n```json\n{"zona": "z1"}\n```')["ok"]
    assert not bg.verificar(p, '{"zona": "z9"}')["ok"]
    assert not bg.verificar(ps[("zona_rcp", "baño 1")], '{"zona": "z1"}')["ok"]   # inventa una ruta entre plantas
    assert bg.verificar(ps[("zona_rcp", "baño 1")], '{"zona": "ninguna"}')["ok"]
    r = next(x for x in bg.generar(g(), "prueba") if x["tipo"] == "ruta")
    assert bg.verificar(r, '{"piezas": ["Dormitorio 1", "living 1"]}')["ok"]       # sin importar mayúsculas
    assert not bg.verificar(r, '{"piezas": ["dormitorio 1", "baño 1", "living 1"]}')["ok"]
    assert not bg.verificar(r, '{"piezas": ["living 1"]}')["ok"]


def test_verificar_tolera_pensamiento_y_rechaza_basura():
    p = next(x for x in bg.generar(g(), "prueba") if x["tipo"] == "planta")
    bueno = f'<think>la pieza está arriba</think>{{"planta": {p["gold"]["planta"]}}}'
    assert bg.verificar(p, bueno)["ok"]
    assert not bg.verificar(p, "no sé")["ok"]
    assert bg.verificar(p, "no sé")["motivo"] == "sin JSON"


def test_prompt_lleva_la_memoria_y_el_formato():
    p = bg.generar(g(), "prueba")[0]
    txt = bg.prompt(ar.memoria(g()), p)
    assert "Planta 0" in txt and p["texto"] in txt and p["formato"] in txt


def test_el_texto_basta_para_responder_todo():
    """Un lector que solo ve la memoria (el oráculo) acierta el 100 %: las respuestas salen del texto."""
    gg = g()
    leido = bg.leer_memoria(ar.memoria(gg))
    for p in bg.generar(gg, "prueba"):
        assert bg.verificar(p, bg.oraculo(p, leido))["ok"], p["id"]


def test_muestra_estratificada_y_reproducible():
    import random
    lista = [(f"t{i}", {}, {}, i % 3) for i in range(30)]
    a = bg._muestra(lista, 9, random.Random("x"))
    b = bg._muestra(lista, 9, random.Random("x"))
    assert a == b and len(a) == 9
    assert sorted(x[3] for x in a) == [0, 0, 0, 1, 1, 1, 2, 2, 2]


def test_trivial_y_enteros():
    ps = bg.generar(g(), "prueba")
    for p in ps:
        assert bg.extraer_json(p["trivial"]) is not None
    c = next(p for p in ps if p["tipo"] == "contar")
    assert not bg.verificar(c, '{"n": %s.9}' % c["gold"]["n"])["ok"]
    assert bg.verificar(c, '{"n": "%s"}' % c["gold"]["n"])["ok"]
    assert not bg.verificar(c, '{"n": true}')["ok"]
