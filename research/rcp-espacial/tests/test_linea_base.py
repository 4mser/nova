"""Kernel y evaluación de la línea base del orquestador (orquestador/linea_base.py)."""
import ast

from orquestador import linea_base as lb


def test_wilson():
    lo, hi = lb.wilson(8, 10)
    assert 0.49 < lo < 0.50 and 0.94 < hi < 0.95
    assert lb.wilson(0, 0) == (0.0, 1.0)


def test_resumen_por_modo_y_tipo():
    banco = [{"id": "a", "tipo": "planta", "gold": {"pieza": "x", "planta": 1}},
             {"id": "b", "tipo": "contar", "gold": {"clase": "chair", "planta": 0, "n": 3}}]
    resp = [{"id": "a", "modo": "sin_pensar", "respuesta": '{"planta": 1}', "segundos": 2.0},
            {"id": "b", "modo": "sin_pensar", "respuesta": "tres sillas", "segundos": 4.0},
            {"id": "a", "modo": "pensar", "respuesta": '{"planta": 0}', "segundos": 9.0}]
    r = lb.resumen(banco, resp)
    s = r["sin_pensar"]
    assert s["total"]["n"] == 2 and s["total"]["ok"] == 1 and s["sin_json"] == 1
    assert s["tipos"]["planta"]["ok"] == 1 and s["tipos"]["contar"]["ok"] == 0
    assert s["segundos_mediana"] == 3.0
    assert r["pensar"]["total"]["ok"] == 0 and r["pensar"]["faltan"] == 1   # «b» no alcanzó a responderse


def test_script_del_kernel_queda_armado():
    banco = [{"id": "c:planta:1", "casa": "c", "tipo": "planta", "texto": "¿En qué planta está «x»?",
              "formato": '{"planta": 0}', "gold": {"pieza": "x", "planta": 0}}]
    s = lb.generar_script(banco, {"c": "Planta 0: x."})
    ast.parse(s)
    assert "@@MEMORIA@@" in s and "Planta 0: x." in s and "c:planta:1" in s
    assert "gold" not in s                                     # el modelo nunca ve la respuesta
