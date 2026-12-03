"""Fase 4 del modo departamento: un id por objeto, uniendo lo que ven distintas fotos.

Cada foto aporta «observaciones»: las componentes de cada clase en la imagen (como el núcleo), partidas además en 3D
(dos sillas a distinta profundidad que se tocan en la imagen son dos observaciones), con sus puntos llevados al marco
común por la pose de la foto. Esto se hace desde los puntos de la cámara y no desde el marco del piso de la foto, así
que una foto sin piso fiable también aporta objetos.

Reglas fijadas el 26-11 con Astra ANTES de ver datos (la ronda está en el informe):
- Vóxel de 10 cm. Dos observaciones son candidatas si son de fotos distintas, de clase compatible (FAMILIAS; el
  resto, clase exacta) y del mismo nivel.
- Cobertura de a sobre b: la fracción de vóxeles de a que tienen un vóxel de b a ≤ 1 vóxel (vecindad de 26). No
  pasa de 1 (la propuesta original, |a ∩ dilatar(b)| / min(|a|, |b|), podía pasar de 1 y dependía del orden).
- Enlace si la observación menor queda cubierta ≥ 0,50, la mayor ≥ 0,15, y hay ≥ 5 vóxeles de apoyo.
- Uno a uno por par de fotos. Si una observación tiene dos candidatas en la misma foto y la mejor no gana por
  ≥ 0,10, el enlace queda pendiente: no se adivina.
- Los enlaces se aplican de mayor a menor puntaje con union-find, y nunca se juntan dos grupos que ya tienen
  observaciones de una misma foto (en una foto, dos componentes son dos cosas). El resultado no depende del orden
  de las fotos (test).
- Confirmado: visto en ≥ 2 fotos (la separación entre cámaras se agrega cuando se conocen los centros).
La evaluación contra la verdad de terreno (Hypersim) usa los ids de instancia solo al puntuar: IoU por (foto, píxel)
> 0,5 (estricto, así el emparejamiento es uno a uno).
"""
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

VOXEL = 0.10
COB_MENOR, COB_MAYOR, APOYO_MIN, VENTAJA = 0.50, 0.15, 5, 0.10
FAMILIAS = [{"table", "desk", "coffee table"}, {"chair", "swivel chair"},
            {"cabinet", "chest of drawers", "wardrobe"}]
CATEGORIAS_OBJETO = {"blando", "elevado", "peligro", "otro"}     # más "door": las piezas se conectan por puertas
CLASES_ESTRUCTURA_OBJETO = {"door", "screen door"}
SUB_MIN_FRACCION = 0.5      # una parte 3D de una componente vale si tiene ≥ la mitad del mínimo de píxeles del núcleo


@dataclass
class Observacion:
    foto: str
    clase: str
    vox: np.ndarray                 # (K, 3) índices enteros de vóxel, únicos
    n_px: int
    hist_gt: dict = field(default_factory=dict)    # id de instancia verdadera -> píxeles (solo para evaluar)
    categoria: str = "otro"
    nivel: int = 0
    pieza: str = None
    zmin: float = None
    zmax: float = None
    _arbol: object = None

    def arbol(self):
        if self._arbol is None:
            self._arbol = cKDTree(self.vox)
        return self._arbol


def familia(clase):
    for i, f in enumerate(FAMILIAS):
        if clase in f:
            return f"familia{i}"
    return clase


def compatibles(a, b):
    return familia(a.clase) == familia(b.clase) and a.nivel == b.nivel


def cobertura(a, b):
    """Fracción de los vóxeles de a con un vóxel de b a distancia de Chebyshev ≤ 1."""
    d, _ = b.arbol().query(a.vox, k=1, p=np.inf, distance_upper_bound=1.5)
    return float(np.mean(np.isfinite(d)))


def _apoyo(a, b):
    d, _ = b.arbol().query(a.vox, k=1, p=np.inf, distance_upper_bound=1.5)
    return int(np.isfinite(d).sum())


def _cajas_se_tocan(a, b):
    return bool(np.all(a.vox.min(0) <= b.vox.max(0) + 1) and np.all(b.vox.min(0) <= a.vox.max(0) + 1))


def enlace(a, b):
    """(puntaje, apoyo) si a y b pasan las reglas de enlace; None si no."""
    if not compatibles(a, b) or not _cajas_se_tocan(a, b):
        return None
    menor, mayor = (a, b) if len(a.vox) <= len(b.vox) else (b, a)
    c_men, c_may = cobertura(menor, mayor), cobertura(mayor, menor)
    apoyo = _apoyo(menor, mayor)
    if c_men >= COB_MENOR and c_may >= COB_MAYOR and apoyo >= APOYO_MIN:
        return c_men + c_may, apoyo
    return None


GRUESA = 5          # vóxeles por celda del prefiltro (0,5 m): solo se comparan observaciones que comparten una


def _pares_cercanos(observaciones):
    """Pares (i, j), i < j, de fotos distintas y clase compatible cuyas cajas (con 1 vóxel de margen) comparten una
    celda gruesa. Es solo un prefiltro: enlace() vuelve a comprobar todo."""
    import itertools
    celdas = {}
    for i, o in enumerate(observaciones):
        lo = np.floor((o.vox.min(0) - 1) / GRUESA).astype(int)
        hi = np.floor((o.vox.max(0) + 1) / GRUESA).astype(int)
        for c in itertools.product(*(range(a, b + 1) for a, b in zip(lo, hi))):
            celdas.setdefault(c, []).append(i)
    pares = set()
    for lista in celdas.values():
        for x, i in enumerate(lista):
            for j in lista[x + 1:]:
                a, b = observaciones[i], observaciones[j]
                if a.foto != b.foto and compatibles(a, b):
                    pares.add((min(i, j), max(i, j)))
    return sorted(pares)


def _clave(o):
    """Orden estable que no depende del orden de entrada."""
    return (o.foto, o.clase, tuple(o.vox.min(0)), tuple(o.vox.max(0)), len(o.vox), o.n_px)


def asociar(observaciones):
    """Grupos de observaciones (listas de índices) que son el mismo objeto, e informe de enlaces."""
    n = len(observaciones)
    orden = sorted(range(n), key=lambda i: _clave(observaciones[i]))
    rango = {i: r for r, i in enumerate(orden)}
    por_par = {}
    for i, j in _pares_cercanos(observaciones):
        a, b = observaciones[i], observaciones[j]
        if a.foto > b.foto:
            i, j, a, b = j, i, b, a
        e = enlace(a, b)
        if e:
            por_par.setdefault((a.foto, b.foto), {})[(i, j)] = e[0]
    candidatos = []
    pendientes = 0
    for _, pares in sorted(por_par.items()):
        # ambigüedad: la mejor opción de cada lado tiene que ganarle a la segunda por VENTAJA
        mejor = {}
        for (i, j), s in pares.items():
            mejor.setdefault(("a", i), []).append(s)
            mejor.setdefault(("b", j), []).append(s)
        ambiguos = set()
        for (lado, k), ss in mejor.items():
            ss = sorted(ss, reverse=True)
            if len(ss) > 1 and ss[0] - ss[1] < VENTAJA:
                ambiguos.add((lado, k))
        usados_a, usados_b = set(), set()
        for (i, j), s in sorted(pares.items(), key=lambda t: (-t[1], rango[t[0][0]], rango[t[0][1]])):
            if ("a", i) in ambiguos or ("b", j) in ambiguos:
                pendientes += 1
                continue
            if i in usados_a or j in usados_b:
                continue
            usados_a.add(i)
            usados_b.add(j)
            candidatos.append((s, rango[i], rango[j], i, j))
    padre = list(range(n))
    fotos_de = {i: {observaciones[i].foto} for i in range(n)}

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    vetados = 0
    for s, _, _, i, j in sorted(candidatos, key=lambda t: (-t[0], t[1], t[2])):
        ri, rj = raiz(i), raiz(j)
        if ri == rj:
            continue
        if fotos_de[ri] & fotos_de[rj]:
            vetados += 1
            continue
        a, b = (ri, rj) if rango[ri] < rango[rj] else (rj, ri)
        padre[b] = a
        fotos_de[a] |= fotos_de.pop(b)
    grupos = {}
    for i in orden:
        grupos.setdefault(raiz(i), []).append(i)
    lista = sorted(grupos.values(), key=lambda g: min(rango[i] for i in g))
    return lista, {"enlaces": len(candidatos), "pendientes": pendientes, "vetados_misma_foto": vetados}


def objeto_global(grupo, observaciones, oid):
    obs = [observaciones[i] for i in grupo]
    vox = np.unique(np.concatenate([o.vox for o in obs]), axis=0)
    c = (vox + 0.5) * VOXEL
    lo, hi = np.percentile(c, 3, axis=0), np.percentile(c, 97, axis=0)
    px = {}
    for o in obs:
        px[o.clase] = px.get(o.clase, 0) + o.n_px
    clase = max(sorted(px), key=px.get)
    piezas = {}
    for o in obs:
        if o.pieza is not None:
            piezas[o.pieza] = piezas.get(o.pieza, 0) + o.n_px
    return {"id": oid, "clase": clase, "categoria": obs[0].categoria, "nivel": obs[0].nivel,
            "n_fotos": len({o.foto for o in obs}), "fotos": sorted({o.foto for o in obs}),
            "confirmado": len({o.foto for o in obs}) >= 2,
            "centro": [round(float(v), 3) for v in np.median(c, 0)],
            "dims_m": [round(float(v), 3) for v in hi - lo],
            "altura_min_m": round(float(vox[:, 2].min() * VOXEL + VOXEL / 2), 3),
            "altura_max_m": round(float(vox[:, 2].max() * VOXEL + VOXEL / 2), 3),
            "n_voxeles": int(len(vox)), "pixeles": int(sum(o.n_px for o in obs)),
            "piezas_fotos": piezas}


# ---------------------------------------------------------------- observaciones de una foto

def separar_3d(Pw, voxel=VOXEL):
    """Etiqueta por punto de las partes 3D conexas (vecindad de 26 entre vóxeles) y cuántas partes hay."""
    v = np.floor(np.asarray(Pw) / voxel).astype(np.int64)
    uv, inv = np.unique(v, axis=0, return_inverse=True)
    lo = uv.min(0)
    rej = np.zeros(tuple(uv.max(0) - lo + 1), bool)
    rej[tuple((uv - lo).T)] = True
    lbl, n = ndimage.label(rej, np.ones((3, 3, 3), bool))
    return lbl[tuple((uv - lo).T)][inv.ravel()] - 1, n


def observaciones_de_foto(foto, m, M, instancia=None, minimo=None):
    """mapas.npz de una foto + su pose cámara -> marco común (4×4) -> lista de Observacion."""
    import json

    import estado_mundo as em
    P = np.asarray(m["puntos"], np.float64)
    H, W = P.shape[:2]
    valido = np.asarray(m["valido"], bool) & np.isfinite(P).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    lab = np.asarray(m["etiquetas"]).astype(int)
    minimo = minimo or max(300, int(0.002 * H * W))
    Pw = P @ M[:3, :3].T + M[:3, 3]
    salida = []
    for k in np.unique(lab[valido]):
        if k < 0:
            continue
        nombre = em.limpiar(nombres.get(int(k), str(k)))
        cat = em.categoria(nombre)
        if cat not in CATEGORIAS_OBJETO and nombre not in CLASES_ESTRUCTURA_OBJETO:
            continue
        lbl, keep = em.componentes((lab == k) & valido, minimo)
        for j in keep:
            msk = lbl == j
            partes, n = separar_3d(Pw[msk])
            for p in range(n):
                sel = partes == p
                if sel.sum() < SUB_MIN_FRACCION * minimo:
                    continue
                q = Pw[msk][sel]
                vox = np.unique(np.floor(q / VOXEL).astype(np.int64), axis=0)
                hist = {}
                if instancia is not None:
                    ids, cnt = np.unique(np.asarray(instancia)[msk][sel], return_counts=True)
                    hist = {int(a): int(b) for a, b in zip(ids, cnt) if a >= 0}
                salida.append(Observacion(foto=foto, clase=nombre, vox=vox, n_px=int(sel.sum()), hist_gt=hist,
                                          categoria=cat if nombre not in CLASES_ESTRUCTURA_OBJETO else "puerta",
                                          zmin=float(np.percentile(q[:, 2], 3)),
                                          zmax=float(np.percentile(q[:, 2], 97))))
    return salida


# ---------------------------------------------------------------- evaluación contra la verdad de terreno

def evaluar(grupos, observaciones, totales_gt, iou_min=0.5):
    """totales_gt: id de instancia -> píxeles válidos en las fotos usadas (las instancias que cuentan).

    Devuelve aciertos (globales con IoU > iou_min contra una instancia, uno a uno), precisión, exhaustividad,
    cuántos globales tienen a cada instancia como mayoría (particiones) y la pureza por observación y por global."""
    n_glob = len(grupos)
    inter = {}
    tam_g = []
    pureza_g = []
    for gi, g in enumerate(grupos):
        h = {}
        for i in g:
            for k, v in observaciones[i].hist_gt.items():
                h[k] = h.get(k, 0) + v
        tam = sum(observaciones[i].n_px for i in g)
        tam_g.append(tam)
        pureza_g.append(max(h.values()) / tam if h and tam else 0.0)
        for k, v in h.items():
            inter[(gi, k)] = v
    pares = []
    for (gi, k), v in inter.items():
        if k not in totales_gt:
            continue
        iou = v / (tam_g[gi] + totales_gt[k] - v)
        if iou > iou_min:
            pares.append((iou, gi, k))
    usados_g, usados_k, aciertos = set(), set(), []
    for iou, gi, k in sorted(pares, reverse=True):
        if gi in usados_g or k in usados_k:
            continue
        usados_g.add(gi)
        usados_k.add(k)
        aciertos.append((gi, k, iou))
    mayoria = {}
    for gi, g in enumerate(grupos):
        h = {}
        for i in g:
            for k, v in observaciones[i].hist_gt.items():
                h[k] = h.get(k, 0) + v
        if h:
            k = max(h, key=h.get)
            mayoria[k] = mayoria.get(k, 0) + 1
    pureza_o = [max(o.hist_gt.values()) / o.n_px if o.hist_gt else 0.0 for o in observaciones]
    n_inst = len(totales_gt)
    return {"globales": n_glob, "instancias": n_inst, "aciertos": len(aciertos),
            "precision": len(aciertos) / n_glob if n_glob else None,
            "exhaustividad": len(aciertos) / n_inst if n_inst else None,
            "globales_por_instancia": {k: mayoria.get(k, 0) for k in totales_gt},
            "pureza_observacion_mediana": float(np.median(pureza_o)) if pureza_o else None,
            "pureza_global_mediana": float(np.median(pureza_g)) if pureza_g else None,
            "emparejados": aciertos}
