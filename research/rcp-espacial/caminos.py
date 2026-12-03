"""Distancia por el piso entre dos puntos, esquivando muebles y peligros, en vez de la línea recta.

Se usa desde aviso.py (parámetro `camino`): con una mesa entre el ayudante y el paciente, la recta subestima el
tiempo de llegada. Solo numpy y scipy; sin redes.

Reglas:
- Camino de 8 vecinos sobre la grilla del piso (celdas de estado_mundo.CELDA, que aquí se lee de la propia grilla).
- `ocupado` y `peligro` se dilatan una celda (el cuerpo no cabe pegado al mueble) y no se cruzan. Si un extremo
  cae en una celda bloqueada (alguien sobre la huella de una silla, un DEA sobre la mesa; la posición del video
  tiene error), el camino parte de la celda libre más cercana, a no más de RADIO_SALIDA_M (0,5 m), y ese primer
  tramo se suma en recta. Si no hay celda libre tan cerca: recta.
- Lo desconocido (`conocido` False, si viene) se cruza con un recargo de 1,5x por celda. El recargo solo orienta la
  búsqueda: los metros que se informan son los reales del camino elegido.
- Una diagonal no corta la esquina de una celda bloqueada.
- Fuera de la grilla o sin camino: línea recta y el aviso "recta" (contra "piso").
"""
import math

import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

RECARGO_DESCONOCIDO = 1.5
RADIO_SALIDA_M = 0.5
# desplazamientos hacia adelante; el grafo es no dirigido, así que con estos cuatro salen los 8 vecinos
_PASOS = ((1, 0), (0, 1), (1, 1), (1, -1))


def _recta(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _celda(grilla, p):
    ix, iy, ok = grilla.indices(np.asarray([[p[0], p[1]]], float))
    return (int(ix[0]), int(iy[0])) if bool(ok[0]) else None


def _celdas_del_camino(grilla, ocupado, peligro, a, b, conocido):
    """(celdas, tamaño de celda, nx, salida_a, salida_b): los índices planos (iy * nx + ix) del camino de a a b, o
    None si no hay. `salida_*` es el largo en recta del punto a la celda libre de la que parte, o None si el punto
    ya estaba en una celda libre."""
    ca, cb = _celda(grilla, a), _celda(grilla, b)
    if ca is None or cb is None:
        return None
    ny, nx = grilla.ny, grilla.nx
    bloqueado = binary_dilation(np.asarray(ocupado, bool) | np.asarray(peligro, bool), structure=np.ones((3, 3), bool))
    celda = float(grilla.centro(1, 0)[0] - grilla.centro(0, 0)[0])
    salidas, ext = [], []
    if bloqueado[ca[1], ca[0]] or bloqueado[cb[1], cb[0]]:
        _, (jy, jx) = distance_transform_edt(bloqueado, return_indices=True)     # celda libre más cercana
    for p, c in ((a, ca), (b, cb)):
        if not bloqueado[c[1], c[0]]:
            salidas.append(None)
            ext.append(c)
            continue
        n = (int(jx[c[1], c[0]]), int(jy[c[1], c[0]]))
        px, py = grilla.centro(n[0], n[1])
        largo = math.hypot(float(px) - p[0], float(py) - p[1])
        if bloqueado[n[1], n[0]] or largo > RADIO_SALIDA_M:
            return None
        salidas.append(largo)
        ext.append(n)
    ca, cb = ext
    factor = np.ones((ny, nx))
    if conocido is not None:
        factor[~np.asarray(conocido, bool)] = RECARGO_DESCONOCIDO
    idx = np.arange(ny * nx).reshape(ny, nx)
    filas, cols, pesos = [], [], []
    for dx, dy in _PASOS:
        ys0, ys1 = (0, ny - dy) if dy >= 0 else (-dy, ny)
        xs0, xs1 = 0, nx - dx
        o = (slice(ys0, ys1), slice(xs0, xs1))                       # celda de origen
        d = (slice(ys0 + dy, ys1 + dy), slice(xs0 + dx, xs1 + dx))   # celda de destino
        libre = ~bloqueado[o] & ~bloqueado[d]
        if dx and dy:                                                # sin cortar esquinas
            libre &= ~bloqueado[ys0:ys1, xs0 + dx:xs1 + dx] & ~bloqueado[ys0 + dy:ys1 + dy, xs0:xs1]
        largo = celda * math.hypot(dx, dy)
        w = largo * (factor[o] + factor[d]) / 2
        filas.append(idx[o][libre])
        cols.append(idx[d][libre])
        pesos.append(w[libre])
    filas, cols, pesos = np.concatenate(filas), np.concatenate(cols), np.concatenate(pesos)
    grafo = coo_matrix((pesos, (filas, cols)), shape=(ny * nx, ny * nx)).tocsr()
    origen, destino = ca[1] * nx + ca[0], cb[1] * nx + cb[0]
    costo, pred = dijkstra(grafo, directed=False, indices=origen, return_predecessors=True)
    if not math.isfinite(costo[destino]):
        return None
    celdas, k = [destino], destino
    while k != origen:
        k = int(pred[k])
        celdas.append(k)
    return celdas[::-1], celda, nx, salidas[0], salidas[1]


def distancia_por_piso(grilla, ocupado, peligro, a, b, conocido=None):
    """(metros, "piso") por un camino que esquiva lo ocupado y lo peligroso, o (metros, "recta") si no se pudo.

    `a` y `b` son (x, y[, z]) en el marco de la grilla. `ocupado` y `peligro` son bool (ny, nx); `conocido`
    (opcional) es bool (ny, nx) con True donde el piso se vio: lo demás es desconocido y cuesta 1,5x."""
    r = _celdas_del_camino(grilla, ocupado, peligro, a, b, conocido)
    if r is None:
        return _recta(a, b), "recta"
    celdas, celda, nx, sa, sb = r
    metros = (sa or 0.0) + (sb or 0.0) + sum(celda * math.hypot((k % nx) - (p % nx), (k // nx) - (p // nx)) for p, k in zip(celdas, celdas[1:]))
    return metros, "piso"


def ruta_por_piso(grilla, ocupado, peligro, a, b, conocido=None):
    """([(x, y), ...], "piso") con los puntos del mismo camino que mide `distancia_por_piso`, de `a` a `b`
    (los extremos son a y b; lo de en medio, centros de celda, empezando por la celda libre de salida si a o b
    estaban en una celda bloqueada), o ([a, b], "recta") si no hay camino."""
    r = _celdas_del_camino(grilla, ocupado, peligro, a, b, conocido)
    if r is None:
        return [(a[0], a[1]), (b[0], b[1])], "recta"
    celdas, _, nx, sa, sb = r
    ix, iy = np.array([k % nx for k in celdas]), np.array([k // nx for k in celdas])
    cx, cy = grilla.centro(ix, iy)
    n = len(celdas)
    medio = [(float(x), float(y)) for i, (x, y) in enumerate(zip(cx, cy))
             if 0 < i < n - 1 or (i == 0 and sa is not None) or (i == n - 1 and sb is not None)]
    return [(a[0], a[1])] + medio + [(b[0], b[1])], "piso"
