"""Árbol del mundo tipo INHerit-SG (planta → pieza → área → objeto, más zonas de RCP) y su memoria en texto."""
from depto import arbol as ar


def obj(oid, clase, x, y, pieza="dormitorio 1", dims=(0.5, 0.5, 0.5)):
    return {"id": oid, "clase": clase, "centro": [x, y, dims[2] / 2], "dims_m": list(dims), "pieza": pieza}


def casa():
    objetos = [obj("o1", "bed", 1.0, 1.0, dims=(2.0, 1.6, 0.5)), obj("o2", "nightstand", 2.2, 0.4),
               obj("o3", "sofa", 5.0, 4.0, pieza="living 1", dims=(2.0, 0.9, 0.8)),
               obj("o4", "coffee table", 5.0, 3.0, pieza="living 1"),
               obj("o5", "table", 8.0, 1.0, pieza="living 1", dims=(1.2, 0.8, 0.75)),
               obj("o6", "chair", 8.0, 0.3, pieza="living 1"), obj("o7", "chair", 8.0, 1.7, pieza="living 1"),
               obj("o8", "wall", 3.0, 2.0, pieza="living 1")]
    piezas = [{"nombre": "dormitorio 1", "planta": 0, "area_m2": 12.0},
              {"nombre": "living 1", "planta": 0, "area_m2": 30.0},
              {"nombre": "baño 1", "planta": 1, "area_m2": 4.0}]
    plantas = [{"nivel": 0, "z_piso": 0.0}, {"nivel": 1, "z_piso": 2.8}]
    zonas = [{"id": "z1", "pieza": "living 1", "centro": [5.0, 1.0], "largo_m": 2.0, "ancho_m": 1.3,
              "esquinas": [[4, 0.35], [6, 0.35], [6, 1.65], [4, 1.65]], "espacio_justo": False}]
    conexiones = [{"a": "dormitorio 1", "b": "living 1", "por": "puerta", "ancho_m": 0.9}]
    return objetos, piezas, plantas, zonas, conexiones


def test_areas_agrupan_por_cercania_y_se_nombran_por_regla():
    objetos, *_ = casa()
    a = ar.areas([o for o in objetos if o["pieza"] == "living 1"])
    etiquetas = sorted(x["etiqueta"] for x in a)
    assert etiquetas == ["comedor", "zona de estar"]
    estar = next(x for x in a if x["etiqueta"] == "zona de estar")
    assert sorted(estar["objetos"]) == ["o3", "o4"]
    assert all("o8" not in x["objetos"] for x in a)          # la estructura no es miembro de un área


def test_mesa_sola_no_es_comedor():
    a = ar.areas([obj("o1", "table", 0, 0)])
    assert a[0]["etiqueta"] == "zona general"


def test_el_arbol_tiene_un_solo_padre_por_nodo():
    g = ar.arbol(*casa(), nombre="casa")
    padres = {}
    for e in g["aristas"]:
        if e["rel"] == "en":
            assert e["de"] not in padres, f"{e['de']} tiene dos padres"
            padres[e["de"]] = e["a"]
    tipos = {n["id"]: n["tipo"] for n in g["nodos"]}
    for n in g["nodos"]:
        if n["tipo"] == "casa":
            continue
        p = tipos[padres[n["id"]]]
        assert p == {"planta": "casa", "pieza": "planta", "area": "pieza", "objeto": "area",
                     "zona_rcp": "pieza"}[n["tipo"]]
    assert any(e["rel"] == "conecta_con" for e in g["aristas"])
    # la zona de RCP queda junto al área más cercana de su pieza
    assert any(e["rel"] == "junto a" and e["de"] == "z1" for e in g["aristas"])


def test_memoria_en_texto_recorre_el_arbol():
    g = ar.arbol(*casa(), nombre="casa")
    txt = ar.memoria(g)
    for palabra in ("Planta 0", "living 1", "zona de estar", "comedor", "zona RCP z1", "dormitorio 1",
                    "conecta con"):
        assert palabra in txt
    assert txt.index("Planta 0") < txt.index("living 1") < txt.index("zona RCP z1")


def test_subgrafo_rcp_busca_en_la_pieza_y_si_no_en_las_vecinas():
    g = ar.arbol(*casa(), nombre="casa")
    s = ar.subgrafo_rcp(g, "living 1")
    assert [z["id"] for z in s["zonas"]] == ["z1"] and s["zonas"][0]["pieza"] == "living 1"
    s = ar.subgrafo_rcp(g, "dormitorio 1")
    assert [z["id"] for z in s["zonas"]] == ["z1"] and s["zonas"][0]["via"] == ["dormitorio 1", "living 1"]
    s = ar.subgrafo_rcp(g, "baño 1")                          # otra planta, sin conexión: no inventa
    assert s["zonas"] == []
