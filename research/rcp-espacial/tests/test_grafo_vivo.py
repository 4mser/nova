"""Capa viva del grafo de la demo (orquestador/grafo_vivo.py): piezas sin parpadeo, hechos y diferencias."""
from orquestador import grafo_vivo as gv


def test_filtrar_piezas_ignora_parpadeos_en_las_puertas():
    serie = [(0.0, "cocina 2"), (0.1, "cocina 2"), (0.2, "baño 1"), (0.3, "cocina 2"), (0.4, "pieza 1"),
             (0.5, "pieza 1"), (0.6, "pieza 1"), (0.7, "pieza 1")]
    filtrada = [p for _, p in gv.filtrar_piezas(serie, 3)]
    assert "baño 1" not in filtrada
    assert filtrada[0] == "cocina 2" and filtrada[-1] == "pieza 1"


def test_en_zona_dentro_y_fuera_del_rectangulo():
    z = {"esquinas": [[0, 0], [2, 0], [2, 1], [0, 1]]}
    assert gv._en_zona((1.0, 0.5), z)
    assert not gv._en_zona((2.5, 0.5), z)


def _cuadro(t, pieza2, postura2, p1, dea, roles=None, edad4=180.0):
    personas = {"P1": dict(pieza="dormitorio 1", postura="acostado", estado="sospecha_paro", edad_s=0.0),
                "P2": dict(pieza=pieza2, postura=postura2, estado="normal", edad_s=0.0),
                "P3": dict(pieza="living 1", postura="de pie", estado="normal", edad_s=0.0),
                "P4": dict(pieza=None, postura="de pie", estado="normal", edad_s=edad4)}
    return dict(t=t, personas=personas, p1=p1, dea=dea, roles=roles or {}, orquestador="")


def test_hechos_y_diferencias_muestran_lo_que_cambio_desde_la_lectura():
    c0 = _cuadro(0, "cocina 2", "de pie", ("sobre", "o161", "sobre la cama"), ("en", "p:pieza 1", "en pieza 1"),
                 {"P2": "comprime (en camino)"})
    c = _cuadro(30, "dormitorio 1", "arrodillado", ("en", "z3", "en el piso, en la zona RCP z3"),
                ("junto a", "P1", "junto a P1"), {"P2": "comprime (comprimiendo)"}, edad4=210.0)
    texto = gv.hechos_en(c)
    assert "en el piso, en la zona RCP z3" in texto and "P2: en dormitorio 1" in texto
    assert "hace 210 s" in texto
    dif = gv.diferencias(c0, c)
    assert "P2: cocina 2 → dormitorio 1" in dif
    assert "P1: sobre la cama → en el piso, en la zona RCP z3" in dif
    assert "DEA: en pieza 1 → junto a P1" in dif
    assert any(d.startswith("P4:") for d in dif)
    assert gv.diferencias(c0, c0) == []
