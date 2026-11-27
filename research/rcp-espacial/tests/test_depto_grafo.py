"""Fase 4: relaciones del grafo del departamento (depto/grafo.py)."""
import numpy as np

from depto import grafo as gf

C = 0.05


def caja(x0, y0, z0, nx=4, ny=4, nz=4):
    g = np.stack(np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij"), -1).reshape(-1, 3)
    return g + np.array([x0, y0, z0])


def glob(oid, clase, vox, pieza="living"):
    vox = np.asarray(vox)
    c = (vox + 0.5) * 0.1
    return {"id": oid, "clase": clase, "centro": [float(v) for v in np.median(c, 0)],
            "altura_min_m": float(vox[:, 2].min() * 0.1 + 0.05), "altura_max_m": float(vox[:, 2].max() * 0.1 + 0.05),
            "pieza": pieza}


def test_lampara_sobre_la_mesa_y_mesa_sobre_el_piso():
    mesa = caja(0, 0, 0, 10, 6, 8)                 # 1,0 × 0,6 m, de 0,05 a 0,75 m
    lampara = caja(4, 2, 8, 2, 2, 4)               # parte en 0,85 m: 0,10 sobre la cubierta
    g = [glob("o1", "table", mesa), glob("o2", "lamp", lampara)]
    vox = {"o1": mesa, "o2": lampara}
    pared = np.zeros((40, 40), bool)
    ar = gf.relaciones(g, vox, {"o1": "living", "o2": "living"}, pared, -1.0, -1.0, C)
    sobre = {(a["de"], a["a"]) for a in ar if a["rel"] == "sobre"}
    assert ("o1", "piso") in sobre and ("o2", "o1") in sobre


def test_junto_a_no_cruza_un_muro_ni_otra_pieza():
    a = caja(0, 0, 0, 3, 3, 3)
    b = caja(5, 0, 0, 3, 3, 3)                     # centros a 0,5 m
    g = [glob("o1", "chair", a), glob("o2", "plant", b)]
    vox = {"o1": a, "o2": b}
    libre = np.zeros((40, 40), bool)
    ar = gf.relaciones(g, vox, {"o1": "living", "o2": "living"}, libre, -1.0, -1.0, C)
    assert any(x["rel"] == "junto a" for x in ar)
    pared = libre.copy()
    pared[:, int((0.4 + 1.0) / C)] = True          # un muro en x = 0,4 m, entre los dos
    ar = gf.relaciones(g, vox, {"o1": "living", "o2": "living"}, pared, -1.0, -1.0, C)
    assert not any(x["rel"] == "junto a" for x in ar)
    g[1]["pieza"] = "dormitorio"
    ar = gf.relaciones(g, vox, {"o1": "living", "o2": "dormitorio"}, libre, -1.0, -1.0, C)
    assert not any(x["rel"] == "junto a" for x in ar)


def test_junto_a_busca_vecinos_en_toda_la_lista():
    # o3 está más cerca de o1 que o2, pero viene después: grafo_escena solo miraba hacia adelante
    objs = [caja(0, 0, 0, 2, 2, 2), caja(7, 0, 0, 2, 2, 2), caja(3, 0, 0, 2, 2, 2)]
    g = [glob(f"o{i + 1}", "otherprop", v) for i, v in enumerate(objs)]
    vox = {f"o{i + 1}": v for i, v in enumerate(objs)}
    ar = gf.relaciones(g, vox, {k: "living" for k in vox}, np.zeros((40, 40), bool), -1.0, -1.0, C)
    pares = {(x["de"], x["a"]) for x in ar if x["rel"] == "junto a"}
    assert ("o1", "o3") in pares
