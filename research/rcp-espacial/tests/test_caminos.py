"""Distancia por el piso entre dos puntos, esquivando muebles, en una grilla sintética de celdas de 0,05 m."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import caminos as ca  # noqa: E402

CELDA = 0.05


class GrillaFalsa:
    """Mismo contrato que estado_mundo.Grilla: x0, y0, nx, ny, indices(xy) y centro(ix, iy)."""

    def __init__(self, nx=100, ny=100, x0=0.0, y0=0.0):
        self.x0, self.y0, self.nx, self.ny = x0, y0, nx, ny

    def indices(self, xy):
        xy = np.asarray(xy, float).reshape(-1, 2)
        ix = np.floor((xy[:, 0] - self.x0) / CELDA).astype(int)
        iy = np.floor((xy[:, 1] - self.y0) / CELDA).astype(int)
        return ix, iy, (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)

    def centro(self, ix, iy):
        return self.x0 + (np.asarray(ix) + 0.5) * CELDA, self.y0 + (np.asarray(iy) + 0.5) * CELDA


def vacio(g):
    return np.zeros((g.ny, g.nx), bool)


def test_sin_mesa_coincide_con_la_recta():
    """Horizontal y a 45° el camino de 8 vecinos es exacto; en otros ángulos sobrestima hasta 8 % (octil)."""
    g = GrillaFalsa()
    for a, b in (((0.5, 0.5), (4.0, 0.5)), ((0.5, 0.5), (3.0, 3.0))):
        m, modo = ca.distancia_por_piso(g, vacio(g), vacio(g), a, b)
        assert modo == "piso" and abs(m - math.hypot(b[0] - a[0], b[1] - a[1])) <= CELDA
    m, modo = ca.distancia_por_piso(g, vacio(g), vacio(g), (0.5, 0.5), (4.0, 3.0))
    recta = math.hypot(3.5, 2.5)
    assert modo == "piso" and recta - CELDA <= m <= recta * 1.08 + CELDA


def test_una_mesa_entre_medio_alarga_el_camino():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[10:90, 48:52] = True                     # tabique en x = 2,4 m, de y = 0,5 a 4,5 m
    m, modo = ca.distancia_por_piso(g, ocupado, vacio(g), (1.0, 2.5), (4.0, 2.5))
    assert modo == "piso" and m > 3.0 + 0.5


def test_peligro_tambien_se_esquiva():
    g = GrillaFalsa()
    peligro = vacio(g)
    peligro[10:90, 48:52] = True
    m, modo = ca.distancia_por_piso(g, vacio(g), peligro, (1.0, 2.5), (4.0, 2.5))
    assert modo == "piso" and m > 3.5


def test_lo_desconocido_se_cruza_y_el_recargo_no_se_suma_a_los_metros():
    g = GrillaFalsa(nx=60, ny=20)
    conocido = np.ones((g.ny, g.nx), bool)
    conocido[:, 20:40] = False                       # franja sin ver que cruza todo el pasillo
    m, modo = ca.distancia_por_piso(g, vacio(g), vacio(g), (0.5, 0.5), (2.5, 0.5), conocido=conocido)
    assert modo == "piso" and abs(m - 2.0) <= CELDA * 1.5


def test_lo_desconocido_se_rodea_cuando_sale_mas_barato():
    g = GrillaFalsa(nx=100, ny=100)
    conocido = np.ones((g.ny, g.nx), bool)
    conocido[45:55, 20:80] = False                   # banda sin ver de 0,5 m de alto, de x = 1 a 4 m
    # cruzar 0,5 m al 1,5x cuesta 0,75; rodearla cuesta más: cruza, pero el largo que se informa es el real
    m, _ = ca.distancia_por_piso(g, vacio(g), vacio(g), (2.5, 1.0), (2.5, 4.0), conocido=conocido)
    assert abs(m - 3.0) <= CELDA * 1.5


def test_fuera_de_la_grilla_o_sin_camino_devuelve_la_recta_y_lo_dice():
    g = GrillaFalsa()
    m, modo = ca.distancia_por_piso(g, vacio(g), vacio(g), (-1.0, 0.5), (2.0, 0.5))
    assert modo == "recta" and abs(m - 3.0) < 1e-9
    ocupado = vacio(g)
    ocupado[:, 48:52] = True                         # pared de lado a lado
    m, modo = ca.distancia_por_piso(g, ocupado, vacio(g), (1.0, 2.5), (4.0, 2.5))
    assert modo == "recta" and abs(m - 3.0) < 1e-9


def test_el_punto_pegado_a_un_mueble_no_queda_encerrado_por_la_dilatacion():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[40:60, 40:60] = True                     # mueble de 1 m, de 2,0 a 3,0 m
    m, modo = ca.distancia_por_piso(g, ocupado, vacio(g), (1.95, 2.5), (4.0, 2.5))   # a una celda del borde
    assert modo == "piso"


def test_ruta_por_piso_rodea_el_tabique_y_calza_con_la_distancia():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[10:90, 48:52] = True
    a, b = (1.0, 2.5), (4.0, 2.5)
    puntos, modo = ca.ruta_por_piso(g, ocupado, vacio(g), a, b)
    metros, _ = ca.distancia_por_piso(g, ocupado, vacio(g), a, b)
    assert modo == "piso"
    assert tuple(puntos[0]) == a and tuple(puntos[-1]) == b
    largo = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(puntos, puntos[1:]))
    assert abs(largo - metros) <= 2 * CELDA            # los extremos son a y b, no los centros de sus celdas
    assert max(p[1] for p in puntos) > 4.5 or min(p[1] for p in puntos) < 0.5   # da la vuelta por un extremo


def test_ruta_por_piso_sin_camino_es_la_recta_y_lo_dice():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[:, 48:52] = True
    puntos, modo = ca.ruta_por_piso(g, ocupado, vacio(g), (1.0, 2.5), (4.0, 2.5))
    assert modo == "recta" and [tuple(p) for p in puntos] == [(1.0, 2.5), (4.0, 2.5)]
    puntos, modo = ca.ruta_por_piso(g, vacio(g), vacio(g), (-1.0, 0.5), (2.0, 0.5))
    assert modo == "recta" and len(puntos) == 2


def test_punto_dentro_de_un_obstaculo_pequeno_sale_al_borde():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[40:60, 40:60] = True                     # silla de 1 m, de 2,0 a 3,0 m
    a, b = (2.4, 2.5), (4.5, 2.5)                    # a, dentro de la silla, a 0,4 m del borde
    m, modo = ca.distancia_por_piso(g, ocupado, vacio(g), a, b)
    assert modo == "piso" and m >= math.hypot(b[0] - a[0], b[1] - a[1])
    puntos, modo = ca.ruta_por_piso(g, ocupado, vacio(g), a, b)
    assert modo == "piso" and tuple(puntos[0]) == a and tuple(puntos[-1]) == b
    x, y = puntos[1]                                  # el segundo punto es la celda libre más cercana
    assert not (1.95 <= x <= 3.05 and 1.95 <= y <= 3.05)  # fuera del mueble dilatado
    largo = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(puntos, puntos[1:]))
    assert abs(largo - m) <= 2 * CELDA


def test_punto_encerrado_mas_alla_de_medio_metro_da_recta():
    g = GrillaFalsa()
    ocupado = vacio(g)
    ocupado[30:70, 30:70] = True                     # bloque de 2 m: el centro queda a 1 m del borde
    m, modo = ca.distancia_por_piso(g, ocupado, vacio(g), (2.5, 2.5), (4.5, 2.5))
    assert modo == "recta" and abs(m - 2.0) < 1e-9
    puntos, modo = ca.ruta_por_piso(g, ocupado, vacio(g), (2.5, 2.5), (4.5, 2.5))
    assert modo == "recta" and len(puntos) == 2
