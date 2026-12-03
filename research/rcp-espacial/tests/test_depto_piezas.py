"""Fase 4: piezas separadas por muros, conectadas por vanos, y rutas por lo libre (depto/piezas.py)."""
import numpy as np

from depto import piezas as pz
from depto import unir

C = unir.CELDA


def dos_piezas(vano=0.8, mueble=True):
    """Dos piezas de 3×3 m separadas por un muro en x = 3 m con un vano de `vano` m en y ∈ [1, 1 + vano]."""
    nx, ny = int(6.1 / C), int(3 / C)
    estado = np.full((ny, nx), unir.LIBRE, np.uint8)
    pared = np.zeros((ny, nx), bool)
    xm = int(3 / C)
    pared[:, xm:xm + 2] = True
    y0, y1 = int(1 / C), int((1 + vano) / C)
    pared[y0:y1, xm:xm + 2] = False
    estado[pared] = unir.OCUPADO
    if mueble:                      # un sofá en medio de la pieza izquierda no la parte en dos
        estado[int(1.2 / C):int(1.8 / C), int(0.5 / C):int(2.5 / C)] = unir.OCUPADO
    return estado, pared


def test_un_muro_con_vano_separa_dos_piezas_y_un_mueble_no():
    estado, pared = dos_piezas()
    reg, n = pz.regiones(estado, pared, C)
    assert n == 2
    izq, der = reg[int(2.5 / C), int(1.5 / C)], reg[int(2.5 / C), int(4.5 / C)]
    assert izq > 0 and der > 0 and izq != der
    assert reg[int(1.5 / C), int(1.5 / C)] == izq            # bajo el sofá sigue siendo la pieza izquierda


def test_sin_muro_es_una_sola_pieza():
    estado, pared = dos_piezas()
    reg, n = pz.regiones(estado, np.zeros_like(pared), C)
    assert n == 1


def test_nombres_por_las_camaras_paradas_adentro_y_se_juntan_iguales():
    estado, pared = dos_piezas()
    reg, n = pz.regiones(estado, pared, C)
    x0 = y0 = 0.0
    cams = [{"x": 1.0, "y": 2.5, "pieza": "living"}, {"x": 2.0, "y": 0.5, "pieza": "living"},
            {"x": 4.5, "y": 2.0, "pieza": "dormitorio"}]
    nombres = pz.nombrar(reg, cams, x0, y0, C)
    assert nombres[reg[int(2.5 / C), int(1.0 / C)]] == "living"
    assert nombres[reg[int(2.0 / C), int(4.5 / C)]] == "dormitorio"


def test_el_vano_conecta_las_piezas_si_se_vio_desde_los_dos_lados():
    estado, pared = dos_piezas(vano=0.8)
    reg, n = pz.regiones(estado, pared, C)
    libre = estado == unir.LIBRE
    todo = np.argwhere(libre)
    izq = {tuple(c) for c in todo if c[1] < int(3 / C)}
    der = {tuple(c) for c in todo if c[1] >= int(3 / C)}
    vistas = {"f1": izq | der, "f2": der}
    lado = {"f1": reg[int(2.5 / C), int(1.0 / C)], "f2": reg[int(2.0 / C), int(4.5 / C)]}
    con = pz.conexiones(reg, libre, vistas, lado, C)
    assert len(con) == 1 and con[0]["ancho_m"] >= 0.6
    solo_un_lado = pz.conexiones(reg, libre, {"f1": izq | der}, {"f1": lado["f1"]}, C)
    assert solo_un_lado == [] or not solo_un_lado[0]["vista_desde_los_dos_lados"]


def test_un_vano_angosto_no_conecta():
    estado, pared = dos_piezas(vano=0.4)
    reg, n = pz.regiones(estado, pared, C)
    libre = estado == unir.LIBRE
    todo = {tuple(c) for c in np.argwhere(libre)}
    lado = {"f1": reg[int(2.5 / C), int(1.0 / C)], "f2": reg[int(2.0 / C), int(4.5 / C)]}
    con = pz.conexiones(reg, libre, {"f1": todo, "f2": todo}, lado, C)
    assert all(c["ancho_m"] < 0.6 for c in con) and not any(c["conecta"] for c in con)


def test_rutas_solo_por_lo_libre():
    estado, pared = dos_piezas(vano=0.8, mueble=False)
    libre = estado == unir.LIBRE
    d = pz.distancias_desde(libre, 0.0, 0.0, C, (1.0, 1.5))
    # a un punto de la otra pieza hay que pasar por el vano: más que la recta
    ix, iy = int(4.5 / C), int(2.8 / C)
    recta = np.hypot(4.5 - 1.0, 2.8 - 1.5)
    assert np.isfinite(d[iy, ix]) and d[iy, ix] > recta
    sin_vano = libre.copy()
    sin_vano[:, int(3 / C):int(3 / C) + 2] = False
    d2 = pz.distancias_desde(sin_vano, 0.0, 0.0, C, (1.0, 1.5))
    assert not np.isfinite(d2[iy, ix])                        # sin ruta observada, nunca la recta
