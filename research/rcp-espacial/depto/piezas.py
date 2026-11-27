"""Fase 4 del modo departamento: piezas separadas por muros, conexiones por vanos y distancias caminables.

Piezas (segmentación morfológica de una grilla de ocupación, como en la literatura de robótica de interiores):
- El dominio es lo observado (libre u ocupado) que no es muro. Los muebles no separan piezas; los muros sí.
- Muro: celdas con puntos de clase muro (MUROS) entre 0,3 y 2,0 m de altura, vistas por al menos una foto.
- Semillas: el dominio a más de CIERRE_PUERTA (0,45 m) de un muro, en componentes de al menos SEMILLA_MIN_M2. Así
  un vano de hasta 0,9 m queda cerrado y las dos piezas nacen separadas.
- Cada semilla vuelve a crecer por el dominio (frente de onda; un empate lo gana el número mayor, siempre igual).
- Nombre: el de las cámaras PARADAS dentro de la región (la etiqueta «pieza» de cada foto, como la anota Benja),
  no el de lo que ve cada foto: una mesa del comedor fotografiada desde el pasillo no pasa al pasillo (Astra).
  Regiones con el mismo nombre son la misma pieza (un mueble largo puede partir una semilla).

conecta_con (umbrales de Astra, 26-11, fijados antes de ver datos):
- Frontera libre entre dos regiones de al menos VANO_MIN (0,60 m) de ancho.
- La franja libre sigue al menos FONDO (0,50 m) hacia cada lado: ≥ VANO_MIN × FONDO m² libres a ≤ FONDO de la
  frontera, en cada región.
- Vista desde los dos lados: al menos una foto tomada desde cada región vio libre alguna celda de la frontera.
La etiqueta «puerta» sola no conecta nada: la puerta (si hay) solo da nombre al vano.

Distancias: Dijkstra de 8 vecinos SOLO por lo libre (lo desconocido no se cruza), con lo bloqueado dilatado una
celda y sin cortar esquinas, como caminos.py. Sin ruta observada la distancia es infinita: nunca la recta.
"""
import math

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from depto import unir

MUROS = {"wall", "windowpane", "column"}
ALTURA_MURO = (0.3, 2.0)
CIERRE_PUERTA = 0.45
SEMILLA_MIN_M2 = 1.0
VANO_MIN, FONDO = 0.60, 0.50
RADIO_SALIDA = 0.5            # m: un origen bloqueado (bajo la cámara nunca se ve el piso) parte de la celda libre
                              # más cercana a no más de esto, como caminos.RADIO_SALIDA_M
_PASOS = ((1, 0), (0, 1), (1, 1), (1, -1))


def regiones(estado, pared, celda, radio=CIERRE_PUERTA, semilla_min_m2=SEMILLA_MIN_M2):
    """(etiquetas (ny, nx) int con 0 fuera del dominio, cuántas regiones)."""
    estado = np.asarray(estado)
    pared = np.asarray(pared, bool)
    dominio = (estado != unir.DESCONOCIDO) & ~pared
    if pared.any():
        dist = ndimage.distance_transform_edt(~pared) * celda
    else:
        dist = np.full(pared.shape, np.inf)
    sem, n = ndimage.label(dominio & (dist > radio), np.ones((3, 3), bool))
    if n:
        tam = np.bincount(sem.ravel(), minlength=n + 1)
        chicas = np.flatnonzero(tam < semilla_min_m2 / (celda * celda))
        sem[np.isin(sem, chicas[chicas > 0])] = 0
    lab = sem.astype(np.int32)
    while True:
        crece = ndimage.grey_dilation(lab, footprint=np.ones((3, 3), bool))
        nuevo = dominio & (lab == 0) & (crece > 0)
        if not nuevo.any():
            break
        lab[nuevo] = crece[nuevo]
    usados = np.unique(lab[lab > 0])
    mapa = np.zeros(int(lab.max()) + 1, np.int32)
    mapa[usados] = np.arange(1, len(usados) + 1)
    return mapa[lab], len(usados)


def celda_de(x, y, x0, y0, celda):
    return int(math.floor((x - x0) / celda)), int(math.floor((y - y0) / celda))


def region_de_punto(reg, x, y, x0, y0, celda, radio=RADIO_SALIDA):
    """Región bajo un punto; si cae fuera de toda región (bajo la cámara), la más cercana a ≤ radio; si no, 0."""
    ix, iy = celda_de(x, y, x0, y0, celda)
    ny, nx = reg.shape
    if not (0 <= ix < nx and 0 <= iy < ny):
        return 0
    if reg[iy, ix] > 0:
        return int(reg[iy, ix])
    d, (jy, jx) = ndimage.distance_transform_edt(reg == 0, return_indices=True)
    if d[iy, ix] * celda > radio:
        return 0
    return int(reg[jy[iy, ix], jx[iy, ix]])


def nombrar(reg, camaras, x0, y0, celda):
    """{región: nombre} por mayoría de las etiquetas de las cámaras paradas adentro."""
    votos = {}
    for c in camaras:
        r = region_de_punto(reg, c["x"], c["y"], x0, y0, celda)
        if r and c.get("pieza"):
            votos.setdefault(r, {}).setdefault(c["pieza"], 0)
            votos[r][c["pieza"]] += 1
    nombres = {}
    for r in range(1, int(reg.max()) + 1):
        v = votos.get(r)
        if not v:
            nombres[r] = f"sin_nombre_{r}"
            continue
        top = max(v.values())
        nombres[r] = "/".join(sorted(k for k, n in v.items() if n == top))
    return nombres


def piezas_por_nombre(reg, nombres):
    """Grilla de piezas (0 = ninguna) juntando regiones de igual nombre, y {id de pieza: nombre}."""
    orden = sorted(set(nombres.values()))
    ids = {nom: i + 1 for i, nom in enumerate(orden)}
    lut = np.zeros(int(reg.max()) + 1, np.int32)
    for r, nom in nombres.items():
        lut[r] = ids[nom]
    return lut[reg], {i: nom for nom, i in ids.items()}


def conexiones(reg, libre, vistas, lado, celda, vano_min=VANO_MIN, fondo=FONDO):
    """Pares de regiones vecinas por lo libre.

    vistas: {foto: conjunto de celdas (iy, ix) que esa foto vio libres}. lado: {foto: región donde está su cámara}."""
    libre = np.asarray(libre, bool)
    ny, nx = reg.shape
    fronteras = {}
    for dy, dx in ((0, 1), (1, 0)):
        a = reg[:ny - dy, :nx - dx]
        b = reg[dy:, dx:]
        la = libre[:ny - dy, :nx - dx] & libre[dy:, dx:]
        m = la & (a > 0) & (b > 0) & (a != b)
        for iy, ix in zip(*np.nonzero(m)):
            ra, rb = int(a[iy, ix]), int(b[iy, ix])
            par = (min(ra, rb), max(ra, rb))
            f = fronteras.setdefault(par, {par[0]: set(), par[1]: set()})
            f[ra].add((int(iy), int(ix)))
            f[rb].add((int(iy + dy), int(ix + dx)))
    salida = []
    for (ra, rb), f in sorted(fronteras.items()):
        ancho = max(len(f[ra]), len(f[rb])) * celda
        borde = np.zeros_like(libre)
        for iy, ix in f[ra] | f[rb]:
            borde[iy, ix] = True
        cerca = ndimage.distance_transform_edt(~borde) * celda <= fondo
        franja = {r: float((cerca & libre & (reg == r)).sum()) * celda * celda for r in (ra, rb)}
        franja_ok = all(v >= vano_min * fondo for v in franja.values())
        celdas = f[ra] | f[rb]
        desde = {r: sorted(ft for ft, lr in lado.items() if lr == r and vistas.get(ft, set()) & celdas)
                 for r in (ra, rb)}
        dos_lados = bool(desde[ra]) and bool(desde[rb])
        cy, cx = np.mean(sorted(celdas), axis=0)
        salida.append({"a": ra, "b": rb, "ancho_m": round(ancho, 2), "franja_m2": {str(k): round(v, 2)
                                                                                for k, v in franja.items()},
                       "franja_ok": franja_ok, "vista_desde_los_dos_lados": dos_lados,
                       "fotos_por_lado": {str(k): v for k, v in desde.items()},
                       "conecta": ancho >= vano_min and franja_ok and dos_lados,
                       "centro_celda": [float(cx), float(cy)]})
    return salida


def _grafo(bloqueado, celda):
    ny, nx = bloqueado.shape
    idx = np.arange(ny * nx).reshape(ny, nx)
    filas, cols, pesos = [], [], []
    for dx, dy in _PASOS:
        ys0, ys1 = (0, ny - dy) if dy >= 0 else (-dy, ny)
        xs0, xs1 = 0, nx - dx
        o = (slice(ys0, ys1), slice(xs0, xs1))
        d = (slice(ys0 + dy, ys1 + dy), slice(xs0 + dx, xs1 + dx))
        ok = ~bloqueado[o] & ~bloqueado[d]
        if dx and dy:
            ok &= ~bloqueado[ys0:ys1, xs0 + dx:xs1 + dx] & ~bloqueado[ys0 + dy:ys1 + dy, xs0:xs1]
        filas.append(idx[o][ok])
        cols.append(idx[d][ok])
        pesos.append(np.full(int(ok.sum()), celda * math.hypot(dx, dy)))
    f, c, p = np.concatenate(filas), np.concatenate(cols), np.concatenate(pesos)
    return coo_matrix((p, (f, c)), shape=(ny * nx, ny * nx)).tocsr()


def bloqueado_de(libre):
    return ndimage.binary_dilation(~np.asarray(libre, bool), np.ones((3, 3), bool))


def distancias_desde(libre, x0, y0, celda, origen, grafo=None, bloqueado=None):
    """Distancia caminable (m) desde `origen` (x, y) a cada celda, solo por lo libre; inf donde no hay ruta."""
    bloq = bloqueado if bloqueado is not None else bloqueado_de(libre)
    ny, nx = bloq.shape
    ix, iy = celda_de(origen[0], origen[1], x0, y0, celda)
    if not (0 <= ix < nx and 0 <= iy < ny):
        return np.full((ny, nx), np.inf)
    extra = 0.0
    if bloq[iy, ix]:
        d, (jy, jx) = ndimage.distance_transform_edt(bloq, return_indices=True)
        ky, kx = int(jy[iy, ix]), int(jx[iy, ix])
        extra = math.hypot(x0 + (kx + 0.5) * celda - origen[0], y0 + (ky + 0.5) * celda - origen[1])
        if bloq[ky, kx] or extra > RADIO_SALIDA:
            return np.full((ny, nx), np.inf)
        iy, ix = ky, kx
    g = grafo if grafo is not None else _grafo(bloq, celda)
    dist = dijkstra(g, directed=False, indices=iy * nx + ix)
    return dist.reshape(ny, nx) + extra
