"""Estado del mundo a partir de mapas.npz (salida de kaggle_modelos.py).

Solo numpy, scipy, PIL, matplotlib y plotly: corre en el PC, sin redes neuronales.

    python estado_mundo.py resultados/<nombre>      # escribe estado_del_mundo.json, imagenes y resultado.html

Pasos: piso por RANSAC -> marco del piso (z hacia arriba) -> grilla de piso libre / ocupado / desconocido ->
paciente (si hay una persona) -> zonas donde cabe una persona acostada mas quien hace la RCP -> instrucciones.
Prototipo de investigacion: no sirve para una emergencia real.
"""
import html
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

CELDA = 0.05                 # m por celda de la grilla del piso
TOL_PISO = 0.05              # m: un punto a menos de esto del plano cuenta como piso
ALTURA_OBST = (0.06, 2.0)    # m: entre estas alturas un punto es obstaculo
CUERPO = (2.0, 0.6)          # largo y ancho de un adulto acostado
RESCATISTA = 0.7             # franja al costado para arrodillarse
ZONA = (CUERPO[0], CUERPO[1] + RESCATISTA)   # 2,0 x 1,3 m
ZONA_JUSTA = (1.8, 1.1)
RADIO_MAX = 8.0              # m: mas lejos no se usa para la grilla
AVISO = ("Prototipo de investigacion. No usar en una emergencia real: ante un paro cardiaco, llama al 131 "
         "y sigue las instrucciones del operador.")

ES = {"floor": "piso", "rug": "alfombra", "bed": "cama", "sofa": "sofa", "armchair": "sillon", "chair": "silla",
      "swivel chair": "silla", "table": "mesa", "desk": "escritorio", "coffee table": "mesa de centro",
      "counter": "meson", "countertop": "meson", "kitchen island": "isla de cocina", "bench": "banca",
      "stool": "banqueta", "ottoman": "pouf", "cushion": "cojin", "pillow": "almohada", "blanket": "frazada",
      "person": "persona", "stairs": "escalera", "stairway": "escalera", "step": "escalon",
      "escalator": "escalera mecanica", "water": "agua", "swimming pool": "piscina", "bathtub": "tina",
      "shower": "ducha", "stove": "cocina", "oven": "horno", "fireplace": "chimenea", "road": "calle",
      "wall": "pared", "door": "puerta", "cabinet": "mueble", "wardrobe": "closet", "chest of drawers": "comoda",
      "bookcase": "estante", "shelf": "repisa", "toilet": "WC", "sink": "lavamanos", "refrigerator": "refrigerador",
      "plant": "planta", "box": "caja", "lamp": "lampara", "television receiver": "televisor",
      "windowpane": "ventana", "curtain": "cortina", "ceiling": "techo", "grass": "pasto", "sidewalk": "vereda",
      "earth": "tierra", "sand": "arena", "car": "auto", "railing": "baranda", "bannister": "baranda",
      "column": "pilar", "seat": "asiento", "cradle": "cuna", "washer": "lavadora", "painting": "cuadro",
      "mirror": "espejo", "computer": "computador", "monitor": "monitor", "basket": "canasto", "bag": "bolso",
      "plaything": "juguete", "radiator": "radiador", "fan": "ventilador", "ashcan": "basurero", "vase": "florero",
      "book": "libro", "chandelier": "lampara", "light": "luz", "pool table": "mesa de pool", "bar": "barra",
      "bottle": "botella", "flower": "flores", "clock": "reloj", "towel": "toalla", "apparel": "ropa",
      "bicycle": "bicicleta", "dishwasher": "lavavajillas", "microwave": "microondas", "trade name": "letrero"}
SUELO = {"floor", "rug", "grass", "sidewalk", "earth", "path", "sand", "field", "land", "runway"}
BLANDO = {"bed", "sofa", "armchair", "cushion", "pillow", "blanket", "ottoman", "cradle", "seat"}
ELEVADO = {"table", "desk", "coffee table", "counter", "countertop", "kitchen island", "bench", "pool table",
           "stool", "chest of drawers", "bar"}
PELIGRO = {"stairs": "escalera (caida)", "stairway": "escalera (caida)", "step": "escalon (caida)",
           "escalator": "escalera mecanica", "water": "agua", "swimming pool": "agua", "sea": "agua",
           "river": "agua", "lake": "agua", "bathtub": "agua", "shower": "agua", "stove": "calor", "oven": "calor",
           "fireplace": "fuego", "road": "transito", "car": "transito", "bus": "transito", "truck": "transito",
           "van": "transito", "minibike": "transito", "bicycle": "transito"}
ESTRUCTURA = {"wall", "ceiling", "sky", "windowpane", "building", "house", "skyscraper", "door", "screen door",
              "curtain", "blind", "column", "painting", "mirror", "light", "chandelier", "sconce", "poster",
              "bulletin board", "signboard", "tree", "mountain", "hill", "fence", "awning"}
CAT = {"sin": 0, "suelo": 1, "blando": 2, "elevado": 3, "peligro": 4, "persona": 5, "estructura": 6, "otro": 7}
COLOR = {1: "#22c55e", 2: "#f97316", 3: "#3b82f6", 4: "#ef4444", 5: "#a855f7", 7: "#eab308"}
COLOR_ZONA = "#06b6d4"


def limpiar(nombre):
    return str(nombre).strip().lower().split(",")[0].split(";")[0].strip()


def categoria(nombre):
    n = limpiar(nombre)
    if n == "person":
        return "persona"
    if n in PELIGRO:
        return "peligro"
    if n in SUELO:
        return "suelo"
    if n in BLANDO:
        return "blando"
    if n in ELEVADO:
        return "elevado"
    if n in ESTRUCTURA:
        return "estructura"
    return "otro"


def espanol(nombre):
    n = limpiar(nombre)
    return ES.get(n, n)


# ---------------------------------------------------------------- piso y marco

def ransac_plano(P, umbral=0.03, iters=400, semilla=0):
    """Plano n.p + d = 0 con mas puntos a menos de `umbral`. Devuelve (n, d, inliers) o None."""
    if len(P) < 50:
        return None
    rng = np.random.default_rng(semilla)
    S = P if len(P) <= 30000 else P[rng.choice(len(P), 30000, replace=False)]
    mejor, plano = -1, None
    for _ in range(iters):
        a, b, c = S[rng.choice(len(S), 3, replace=False)]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-9:
            continue
        n = n / nn
        d = -n @ a
        cuenta = np.count_nonzero(np.abs(S @ n + d) < umbral)
        if cuenta > mejor:
            mejor, plano = cuenta, (n, d)
    if plano is None:
        return None
    n, d = plano
    for _ in range(2):  # refinar con minimos cuadrados sobre los inliers
        inl = np.abs(P @ n + d) < umbral
        Q = P[inl]
        c = Q.mean(0)
        n2 = np.linalg.svd(Q - c, full_matrices=False)[2][2]
        n, d = (n2 if n2 @ n >= 0 else -n2), None
        d = -n @ c
    inl = np.abs(P @ n + d) < umbral
    if d < 0:  # que la camara (origen) quede del lado positivo: n apunta hacia arriba
        n, d = -n, -d
    return n, float(d), inl


def orientacion_ok(n):
    """Con el celular derecho e inclinado hacia abajo, el 'arriba' en coordenadas OpenCV tiene y < 0."""
    return n[1] < -0.25 and abs(n[0]) < 0.5


def ajustar_piso(P, N, cat, valido, hay_normales):
    avisos = []
    pts_suelo = valido & (cat == CAT["suelo"])
    if pts_suelo.sum() >= max(1500, 0.01 * valido.size):
        r = ransac_plano(P[pts_suelo])
        if r is not None and orientacion_ok(r[0]) and r[1] > 0.2:
            n, d, inl = r
            rms = float(np.sqrt(np.mean((P[pts_suelo][inl] @ n + d) ** 2)))
            return n, d, "etiquetas de piso", rms, avisos
        avisos.append("el piso etiquetado no dio un plano creible; se busca por geometria")
    # sin etiquetas: superficies que miran hacia arriba, y de ellas la mas baja con buen soporte
    cand = valido & ~np.isin(cat, [CAT["persona"], CAT["blando"], CAT["elevado"]])
    if hay_normales:
        cand &= (N[..., 1] < -0.25) & (np.abs(N[..., 0]) < 0.5)
    else:
        filas = np.arange(P.shape[0])[:, None] >= P.shape[0] * 0.5
        cand &= filas
    Pc = P[cand]
    planos = []
    resto = np.ones(len(Pc), bool)
    for i in range(4):
        r = ransac_plano(Pc[resto], semilla=i)
        if r is None:
            break
        n, d, inl = r
        if inl.sum() < 0.03 * len(Pc):
            break
        if orientacion_ok(n):
            planos.append((d, n, inl.sum(), r))
        idx = np.flatnonzero(resto)
        resto[idx[inl]] = False
    if not planos:
        raise RuntimeError("no encontre el piso: saca la foto con el piso a la vista (al menos un tercio)")
    d, n, _, (n, d, inl) = max(planos, key=lambda t: t[0])
    rms = float(np.sqrt(np.mean((Pc[np.abs(Pc @ n + d) < 0.03] @ n + d) ** 2)))
    avisos.append("piso estimado solo por geometria (sin etiqueta de piso)")
    return n, d, "geometria", rms, avisos


def marco_piso(n, d):
    """Filas de R = ejes del piso en coordenadas de camara: x (derecha), y (adelante), z (arriba)."""
    z = n / np.linalg.norm(n)
    ex = np.array([1.0, 0.0, 0.0])
    x = ex - (ex @ z) * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z]), -d * z


def a_piso(P, R, O):
    return (P - O) @ R.T


def a_camara(Q, R, O):
    return Q @ R + O


# ---------------------------------------------------------------- grilla

class Grilla:
    def __init__(self, xy):
        lo = np.minimum(np.percentile(xy, 0.5, axis=0), 0.0) - 0.5
        hi = np.maximum(np.percentile(xy, 99.5, axis=0), 0.0) + 0.5
        lo, hi = np.maximum(lo, -RADIO_MAX), np.minimum(hi, RADIO_MAX)
        self.x0, self.y0 = lo
        self.nx = int(math.ceil((hi[0] - lo[0]) / CELDA))
        self.ny = int(math.ceil((hi[1] - lo[1]) / CELDA))

    def indices(self, xy):
        ix = np.floor((xy[:, 0] - self.x0) / CELDA).astype(int)
        iy = np.floor((xy[:, 1] - self.y0) / CELDA).astype(int)
        ok = (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)
        return ix, iy, ok

    def contar(self, xy):
        ix, iy, ok = self.indices(xy)
        c = np.zeros((self.ny, self.nx), np.int32)
        np.add.at(c, (iy[ok], ix[ok]), 1)
        return c

    def centro(self, ix, iy):
        return self.x0 + (np.asarray(ix) + 0.5) * CELDA, self.y0 + (np.asarray(iy) + 0.5) * CELDA

    def extent(self):
        return [self.x0, self.x0 + self.nx * CELDA, self.y0, self.y0 + self.ny * CELDA]


def nucleo_rect(largo, ancho, ang):
    h = int(math.ceil(math.hypot(largo, ancho) / 2 / CELDA))
    r = np.arange(-h, h + 1) * CELDA
    dx, dy = np.meshgrid(r, r)  # filas = y, columnas = x
    c, s = math.cos(ang), math.sin(ang)
    u = dx * c + dy * s
    v = -dx * s + dy * c
    return ((np.abs(u) <= largo / 2) & (np.abs(v) <= ancho / 2)).astype(float), h


def esquinas(cx, cy, largo, ancho, ang):
    c, s = math.cos(ang), math.sin(ang)
    eu, ev = np.array([c, s]), np.array([-s, c])
    return [list(map(float, np.array([cx, cy]) + a * largo / 2 * eu + b * ancho / 2 * ev))
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def buscar_zonas(libre, grilla, ref, peligro, n_max=3):
    # una celda de margen: la grilla mira centros de celda, asi la zona nunca roza un obstaculo
    bloq = ndimage.binary_dilation(~libre, iterations=1, border_value=1)
    dist_pel = ndimage.distance_transform_edt(~peligro) * CELDA if peligro.any() else None
    for (largo, ancho), justo in ((ZONA, False), (ZONA_JUSTA, True)):
        todos = []
        for grados in range(0, 180, 15):
            ang = math.radians(grados)
            k, h = nucleo_rect(largo, ancho, ang)
            pad = np.pad(bloq.astype(float), h, constant_values=1.0)  # fuera de la grilla = desconocido
            choques = fftconvolve(pad, k, mode="same")[h:-h, h:-h]
            iy, ix = np.nonzero(choques < 0.5)
            if len(ix) == 0:
                continue
            cx, cy = grilla.centro(ix, iy)
            dist = np.hypot(cx - ref[0], cy - ref[1])
            punt = np.exp(-dist / 2.5)
            dp = dist_pel[iy, ix] if dist_pel is not None else np.full(len(ix), np.inf)
            punt = punt * np.clip(dp / 1.0, 0.3, 1.0)
            todos.append(np.stack([punt, cx, cy, dist, dp, np.full(len(ix), ang)], 1))
        if not todos:
            continue
        todos = np.concatenate(todos)
        todos = todos[np.argsort(-todos[:, 0])]
        elegidos = []
        for p, cx, cy, dist, dp, ang in todos:
            if all(math.hypot(cx - e["centro"][0], cy - e["centro"][1]) > 1.0 for e in elegidos):
                elegidos.append(dict(
                    id=f"z{len(elegidos) + 1}", centro=[round(float(cx), 2), round(float(cy), 2)],
                    angulo_grados=round(math.degrees(ang)), largo_m=largo, ancho_m=ancho,
                    esquinas=[[round(a, 3), round(b, 3)] for a, b in esquinas(cx, cy, largo, ancho, ang)],
                    distancia_referencia_m=round(float(dist), 2), puntaje=round(float(p), 3),
                    distancia_peligro_m=None if not np.isfinite(dp) else round(float(dp), 2),
                    espacio_justo=justo))
                if len(elegidos) == n_max:
                    break
        return elegidos
    return []


# ---------------------------------------------------------------- escena

def componentes(mascara, minimo):
    lbl, n = ndimage.label(mascara)
    if n == 0:
        return lbl, []
    tam = np.bincount(lbl.ravel())
    return lbl, [k for k in range(1, n + 1) if tam[k] >= minimo]


def resumen_puntos(Q):
    q = Q[np.isfinite(Q).all(1)]
    if len(q) < 10:
        return None
    lo, hi = np.percentile(q, 3, axis=0), np.percentile(q, 97, axis=0)
    return dict(centro=[round(float(v), 2) for v in np.median(q, 0)],
                dims_m=[round(float(v), 2) for v in hi - lo], altura_max_m=round(float(hi[2]), 2),
                altura_min_m=round(float(lo[2]), 2))


def direccion(v):
    vx, vy = v
    if abs(vx) > abs(vy):
        return "a la derecha" if vx > 0 else "a la izquierda"
    return "mas lejos de la camara" if vy > 0 else "mas cerca de la camara"


def construir_estado(m, info=None):
    info = info or {}
    P = m["puntos"].astype(np.float64)
    N = m["normales"].astype(np.float64)
    H, W = P.shape[:2]
    valido = m["valido"] & np.isfinite(P).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    lab = m["etiquetas"].astype(int)
    hay_etiquetas = bool((lab >= 0).any()) and bool(nombres)
    lut = {k: CAT[categoria(v)] for k, v in nombres.items()}
    cat = np.zeros((H, W), np.int8)
    for k, c in lut.items():
        cat[lab == k] = c
    hay_normales = bool(np.mean(np.abs(N[valido]).sum(-1) > 0.5) > 0.5)

    n, d, metodo, rms, avisos = ajustar_piso(P, N, cat, valido, hay_normales)
    R, O = marco_piso(n, d)
    Q = np.full_like(P, np.nan)
    Q[valido] = a_piso(P[valido], R, O)
    h = Q[..., 2]
    Nf = N @ R.T
    arriba = Nf[..., 2] > math.cos(math.radians(20)) if hay_normales else np.ones((H, W), bool)
    radio = np.hypot(Q[..., 0], Q[..., 1])
    cerca = valido & (radio < RADIO_MAX)
    if not (0.8 <= d <= 2.0):
        avisos.append(f"la camara quedo a {d:.2f} m del piso (lo normal es 1 a 1,8 m): la escala puede estar mal")

    # grilla del piso
    base = cerca & (h < 2.0)
    grilla = Grilla(Q[base][:, :2])
    a_ras = cerca & (np.abs(h) < TOL_PISO)
    if hay_etiquetas:
        libre_pt = a_ras & ((cat == CAT["suelo"]) | ((cat == CAT["sin"]) & arriba))
    else:
        libre_pt = a_ras & arriba
    obst_pt = cerca & (h > ALTURA_OBST[0]) & (h < ALTURA_OBST[1]) & (cat != CAT["persona"])
    pel_pt = cerca & (cat == CAT["peligro"]) & (h < 2.0)
    desnivel_pt = cerca & (h < -0.15)
    pers_pt = cerca & (cat == CAT["persona"]) & (h < 2.0)
    ocupado = grilla.contar(Q[obst_pt][:, :2]) >= 2
    peligro = (grilla.contar(Q[pel_pt][:, :2]) >= 2) | (grilla.contar(Q[desnivel_pt][:, :2]) >= 5)
    persona_celdas = grilla.contar(Q[pers_pt][:, :2]) >= 2
    libre = grilla.contar(Q[libre_pt][:, :2]) >= 1
    libre = ndimage.binary_closing(libre, np.ones((3, 3), bool)) & ~ocupado & ~peligro

    # objetos y superficies (componentes conexas de cada clase en la imagen)
    minimo = max(300, int(0.002 * H * W))
    objetos, comp_id = [], np.zeros((H, W), np.int32)
    if hay_etiquetas:
        for k in np.unique(lab[valido]):
            nombre = nombres.get(int(k), str(k))
            c = categoria(nombre)
            if c in ("estructura", "persona"):
                continue
            lbl, keep = componentes((lab == k) & valido, minimo)
            for j in keep:
                msk = lbl == j
                r = resumen_puntos(Q[msk])
                if r is None:
                    continue
                horiz = msk & arriba
                area = (grilla.contar(Q[horiz & cerca][:, :2]) > 0).sum() * CELDA ** 2
                o = dict(id=f"o{len(objetos) + 1}", clase=limpiar(nombre), nombre=espanol(nombre), categoria=c,
                         firme={"suelo": True, "elevado": True, "blando": False}.get(c), **r,
                         altura_superficie_m=(round(float(np.median(h[horiz])), 2) if horiz.sum() > 50 else None),
                         area_horizontal_visible_m2=round(float(area), 2), pixeles=int(msk.sum()))
                if c == "peligro":
                    o["peligro"] = PELIGRO[limpiar(nombre)]
                objetos.append(o)
                comp_id[msk] = len(objetos)
        objetos.sort(key=lambda o: -o["pixeles"])

    # paciente: la persona mas grande en la foto
    paciente = None
    lbl, keep = componentes((cat == CAT["persona"]) & valido, max(500, int(0.003 * H * W)))
    if keep:
        tam = {j: int((lbl == j).sum()) for j in keep}
        j = max(tam, key=tam.get)
        msk = lbl == j
        q = Q[msk]
        q = q[np.isfinite(q).all(1)]
        h5, h98 = np.percentile(q[:, 2], [5, 98])
        xy = q[:, :2] - q[:, :2].mean(0)
        eje = np.linalg.svd(xy, full_matrices=False)[2][0]
        largo = float(np.subtract(*np.percentile(xy @ eje, [98, 2])))
        borde = bool(msk[0].any() or msk[-1].any() or msk[:, 0].any() or msk[:, -1].any())
        if h98 < 0.95 and (largo > 0.9 or borde):  # cortado por el borde: el largo visible no sirve
            postura = "acostado"
        elif h98 > 1.35:
            postura = "de pie"
        else:
            postura = "sentado o agachado"
        anillo = ndimage.binary_dilation(msk, iterations=max(5, H // 60)) & ~msk & valido
        ids = comp_id[anillo]
        ids = ids[ids > 0]
        sobre = None
        if h5 < 0.15:
            sobre = dict(nombre="piso", categoria="suelo", firme=True, objeto=None)
        else:
            cands = [i for i in ids if objetos[i - 1]["categoria"] in ("blando", "elevado")]
            if cands:
                o = objetos[np.bincount(cands).argmax() - 1]
                sobre = dict(nombre=o["nombre"], categoria=o["categoria"], firme=o["firme"], objeto=o["id"])
            else:
                sobre = dict(nombre="algo elevado sin identificar", categoria="elevado", firme=None, objeto=None)
        torso = np.median(q, 0)
        paciente = dict(postura=postura, sobre=sobre, torso=[round(float(v), 2) for v in torso],
                        altura_max_m=round(float(h98), 2), largo_visible_m=round(largo, 2),
                        cortado_en_borde=borde, pixeles=tam[j])
        if sobre["categoria"] == "suelo":
            libre = libre | (persona_celdas & ~ocupado & ~peligro)
        # el paciente no cuenta como peligro ni como obstaculo para su propia zona

    ref = paciente["torso"][:2] if paciente else [0.0, 0.0]
    zonas = buscar_zonas(libre, grilla, ref, peligro)

    fx_norm = float(m["intrinsecos"][0, 0])
    fov = math.degrees(2 * math.atan(0.5 / fx_norm)) if fx_norm < 5 else math.degrees(2 * math.atan(W / 2 / fx_norm))
    superficies = [o for o in objetos if o["categoria"] in ("suelo", "blando", "elevado")]
    otros = [o for o in objetos if o["categoria"] not in ("suelo", "blando", "elevado")]
    estado = dict(
        version=1, aviso=AVISO,
        fuente=dict(nombre=info.get("nombre"), tamano_px=[W, H], fov_x_grados=round(fov, 1),
                    geometria=info.get("modelo_geometria", "MoGe-2"), segmentacion=info.get("segmentador"),
                    fov_desde_exif=info.get("fov_x_dado")),
        marco=dict(descripcion="metros; x a la derecha y y hacia adelante sobre el piso, z hacia arriba; "
                               "origen en el piso bajo la camara",
                   altura_camara_m=round(d, 2), metodo_piso=metodo, planitud_piso_rms_cm=round(rms * 100, 1),
                   avisos=avisos),
        piso=dict(libre_visible_m2=round(float(libre.sum()) * CELDA ** 2, 2),
                  ocupado_m2=round(float(ocupado.sum()) * CELDA ** 2, 2), celda_m=CELDA,
                  nota="lo que la foto no ve cuenta como desconocido, nunca como libre"),
        superficies=superficies[:12], objetos=otros[:12],
        peligros=[dict(id=o["id"], tipo=o["peligro"], nombre=o["nombre"], centro=o["centro"]) for o in otros
                  if o["categoria"] == "peligro"],
        paciente=paciente,
        referencia=dict(tipo="paciente" if paciente else "camara", xy=[round(float(v), 2) for v in ref]),
        vitales=dict(presion_mmHg=None, pulso_lpm=None, spo2=None,
                     fuente="sin conectar (siguiente etapa: monitor BLE 0x1810 por MQTT)"),
        candidatos_rcp=zonas)
    estado["instrucciones"] = instrucciones(estado)
    extras = dict(Q=Q, cat=cat, valido=valido, grilla=grilla, libre=libre, ocupado=ocupado, peligro=peligro,
                  persona=persona_celdas, R=R, O=O)
    return estado, extras


def instrucciones(e):
    t = ["Llama al 131 (SAMU) y pide que alguien traiga un DEA."]
    p, zs = e["paciente"], e["candidatos_rcp"]
    z = zs[0] if zs else None
    ref = e["referencia"]["xy"]
    donde = (lambda z: f"a {z['distancia_referencia_m']:.1f} m, "
                       f"{direccion((z['centro'][0] - ref[0], z['centro'][1] - ref[1]))} (vista desde la foto)")
    if p is None:
        t.append("No veo a una persona en la foto: uso como referencia el lugar desde donde la sacaste.")
        if z:
            t.append(f"Zona 1 para la RCP: {donde(z)}.")
    elif p["sobre"]["categoria"] == "suelo":
        if z and z["distancia_referencia_m"] < 0.7:
            t.append("Ya esta en el piso y hay espacio: hazle la RCP ahi mismo, sin moverlo.")
        elif z:
            t.append(f"Esta en el piso pero sin espacio libre a su alrededor: despeja o muevelo lo justo a la "
                     f"zona 1, {donde(z)}.")
    else:
        blando = "blanda" if p["sobre"]["firme"] is False else "elevada"
        if z:
            t.append(f"Esta sobre {p['sobre']['nombre']} (superficie {blando}): bajalo al piso, a la zona 1, "
                     f"{donde(z)}.")
        else:
            t.append(f"Esta sobre {p['sobre']['nombre']} (superficie {blando}): bajalo al piso firme mas cercano.")
    if not z:
        t.append("No veo un espacio de piso libre de 2,0 x 1,3 m. Despeja el piso o saca otra foto con mas piso.")
    elif z["espacio_justo"]:
        t.append("El espacio es justo (1,8 x 1,1 m): corre lo que estorbe si puedes.")
    if z and z["distancia_peligro_m"] is not None and z["distancia_peligro_m"] < 2.0:
        tipos = ", ".join(sorted({x["tipo"] for x in e["peligros"]})) or "desnivel"
        t.append(f"Ojo: peligro cerca de la zona ({tipos}) a {z['distancia_peligro_m']:.1f} m.")
    if p is None or p["postura"] == "acostado" or True:
        t.append("Boca arriba sobre el piso; compresiones al centro del pecho, 100 a 120 por minuto y 5 a 6 cm "
                 "de profundidad, sin parar hasta que llegue el DEA o la ambulancia.")
    for a in e["marco"]["avisos"]:
        if "escala" in a:
            t.append("Ojo: " + a + ".")
    return t


# ---------------------------------------------------------------- dibujos

def proyectar(Pc, K, W, H):
    z = Pc[:, 2]
    if K[0, 0] < 5:  # intrinsecos normalizados (MoGe / utils3d): u en [0, 1]
        return (Pc[:, 0] / z * K[0, 0] + K[0, 2]) * W, (Pc[:, 1] / z * K[1, 1] + K[1, 2]) * H, z
    return Pc[:, 0] / z * K[0, 0] + K[0, 2], Pc[:, 1] / z * K[1, 1] + K[1, 2], z


def error_proyeccion(m):
    """Mediana en px entre el pixel de cada punto y su proyeccion: confirma la convencion de intrinsecos."""
    P = m["puntos"]
    H, W = P.shape[:2]
    v, u = np.mgrid[0:H:17, 0:W:17]
    p = P[v, u]
    ok = np.isfinite(p).all(-1)
    pu, pv, _ = proyectar(p[ok].astype(float), m["intrinsecos"], W, H)
    return float(np.median(np.hypot(pu - (u[ok] + 0.5), pv - (v[ok] + 0.5))))


def dibujar(estado, extras, m, carpeta):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    rgb = m["rgb"]
    H, W = rgb.shape[:2]
    R, O, K = extras["R"], extras["O"], m["intrinsecos"]
    cat = extras["cat"]

    # 1. foto anotada
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(rgb)
    capa = np.zeros((H, W, 4))
    for c, col in COLOR.items():
        capa[cat == c] = (*to_rgb(col), 0.38)
    ax.imshow(capa)
    for i, z in enumerate(estado["candidatos_rcp"]):
        es = np.array(z["esquinas"] + [z["esquinas"][0]])
        t = np.linspace(0, 1, 40)
        borde = np.concatenate([a + (b - a) * t[:, None] for a, b in zip(es[:-1], es[1:])])
        Pc = a_camara(np.c_[borde, np.zeros(len(borde))], R, O)
        u, v, zz = proyectar(Pc, K, W, H)
        u[zz < 0.05] = np.nan
        ax.plot(u, v, color=COLOR_ZONA if i == 0 else "white", lw=3.2 if i == 0 else 1.6,
                ls="-" if i == 0 else "--")
        cu, cv, cz = proyectar(a_camara(np.array([[*z["centro"], 0.0]]), R, O), K, W, H)
        if cz[0] > 0.05 and 0 <= cu[0] < W and 0 <= cv[0] < H:
            ax.text(cu[0], cv[0], f"RCP {i + 1}", color="black", fontsize=11, ha="center", va="center",
                    weight="bold", bbox=dict(boxstyle="round", fc=COLOR_ZONA if i == 0 else "white", ec="none"))
    p = estado["paciente"]
    if p:
        u, v, _ = proyectar(a_camara(np.array([p["torso"]]), R, O), K, W, H)
        ax.plot(u, v, "o", ms=12, mfc="none", mec="white", mew=3)
        ax.text(u[0], v[0] - H * 0.04, f"paciente ({p['postura']})", color="white", ha="center", fontsize=10,
                weight="bold", bbox=dict(boxstyle="round", fc=COLOR[5], ec="none"))
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    fig.savefig(carpeta / "foto_anotada.png")
    plt.close(fig)
    dibujar_mapa(estado, extras, carpeta)
    dibujar_3d(extras["Q"][extras["valido"]], rgb[extras["valido"]], estado, carpeta)


def dibujar_mapa(estado, extras, carpeta, camaras=None):
    """Planta del piso. `camaras`: centros de camara (N, 3) en el marco del piso, para un escaneo."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    p = estado["paciente"]
    g = extras["grilla"]
    img = np.ones((g.ny, g.nx, 3)) * np.array(to_rgb("#f1f5f9"))
    img[extras["libre"]] = to_rgb("#86efac")
    img[extras["ocupado"]] = to_rgb("#475569")
    img[extras["peligro"]] = to_rgb("#f87171")
    img[extras["persona"]] = to_rgb("#c084fc")
    fig, ax = plt.subplots(figsize=(7, 7 * g.ny / max(g.nx, 1) + 0.6), dpi=140)
    ax.imshow(img, origin="lower", extent=g.extent(), interpolation="nearest")
    for i, z in enumerate(estado["candidatos_rcp"]):
        es = np.array(z["esquinas"] + [z["esquinas"][0]])
        ax.plot(es[:, 0], es[:, 1], color="#0891b2" if i == 0 else "#0f172a", lw=2.5 if i == 0 else 1.2,
                ls="-" if i == 0 else "--")
        ax.text(*z["centro"], f"RCP {i + 1}", ha="center", va="center", fontsize=9, weight="bold")
    for o in estado["superficies"] + estado["objetos"]:
        if o["categoria"] != "suelo" and o["altura_min_m"] < 1.5:  # sin lamparas ni ventiladores de techo
            ax.text(o["centro"][0], o["centro"][1], o["nombre"], fontsize=7, ha="center", color="#0f172a",
                    bbox=dict(boxstyle="round", fc="white", ec="none", alpha=0.7))
    if p:
        ax.plot(*p["torso"][:2], "X", ms=12, color="#7e22ce")
    if camaras is not None:
        ax.plot(camaras[:, 0], camaras[:, 1], "-o", ms=3, lw=1, color="#0f172a", label="recorrido de la camara")
        ax.legend(loc="upper right", fontsize=7)
    ax.plot(0, 0, marker="^", ms=12, color="#0f172a")
    ax.annotate("camara", (0, 0), (0, -0.35), ha="center", fontsize=8)
    ax.set_xlabel("x (m), derecha")
    ax.set_ylabel("y (m), hacia adelante")
    ax.set_title("Piso visto desde arriba: verde libre, gris ocupado, rojo peligro, blanco desconocido", fontsize=9)
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(carpeta / "mapa.png")
    plt.close(fig)


def dibujar_3d(q, col, estado, carpeta, camaras=None, max_puntos=90000, tam=1.6):
    """Nube (N, 3) en el marco del piso con colores (N, 3) uint8, zonas de RCP y paciente, en HTML local."""
    p = estado["paciente"]
    try:
        import plotly.graph_objects as go
        sel = np.isfinite(q).all(1) & (q[:, 2] < 2.3) & (np.hypot(q[:, 0], q[:, 1]) < RADIO_MAX)
        idx = np.flatnonzero(sel)
        if len(idx) > max_puntos:
            idx = np.random.default_rng(0).choice(idx, max_puntos, replace=False)
        q, col = q[idx], col[idx]
        trazos = [go.Scatter3d(x=q[:, 0], y=q[:, 1], z=q[:, 2], mode="markers", name="foto",
                               marker=dict(size=tam, color=[f"rgb({r},{g_},{b})" for r, g_, b in col]))]
        for i, z in enumerate(estado["candidatos_rcp"]):
            es = np.array(z["esquinas"] + [z["esquinas"][0]])
            trazos.append(go.Scatter3d(x=es[:, 0], y=es[:, 1], z=np.full(len(es), 0.02), mode="lines",
                                       name=f"RCP {i + 1}", line=dict(width=8 if i == 0 else 4, color=COLOR_ZONA)))
        if p:
            trazos.append(go.Scatter3d(x=[p["torso"][0]], y=[p["torso"][1]], z=[p["torso"][2]], name="paciente",
                                       mode="markers", marker=dict(size=8, color=COLOR[5])))
        if camaras is not None:
            trazos.append(go.Scatter3d(x=camaras[:, 0], y=camaras[:, 1], z=camaras[:, 2], name="recorrido",
                                       mode="lines+markers", marker=dict(size=3, color="#0f172a"),
                                       line=dict(width=4, color="#0f172a")))
        else:
            trazos.append(go.Scatter3d(x=[0, 0], y=[0, 0], z=[0, estado["marco"]["altura_camara_m"]],
                                       name="camara", mode="lines+markers", line=dict(width=5, color="#0f172a")))
        fig3 = go.Figure(trazos)
        fig3.update_layout(scene=dict(aspectmode="data", xaxis_title="x (m)", yaxis_title="y (m)",
                                      zaxis_title="z (m)"), margin=dict(l=0, r=0, t=30, b=0),
                           title="Estado del mundo en 3D (metros, piso en z = 0)")
        fig3.write_html(carpeta / "vista_3d.html", include_plotlyjs=True)
    except ImportError:
        pass


FIGURAS_FOTO = [("foto_anotada.png", "Foto con superficies y zona de RCP marcadas",
                 "Verde piso, naranja blando, azul firme elevado, rojo peligro, morado persona. Celeste: zona 1 de "
                 "RCP; blanco punteado: alternativas."),
                ("mapa.png", "Mapa del piso visto desde arriba", "Planta del piso en metros.")]


def pagina(estado, carpeta, figuras=FIGURAS_FOTO, titulo="Estado del mundo"):
    figs = "".join(f'<figure class="card"><img src="{f}" alt="{html.escape(a)}"><figcaption>{html.escape(c)} '
                   f'<a href="vista_3d.html">Abrir la vista 3D</a>.</figcaption></figure>' for f, a, c in figuras)
    ins ="".join(f"<li>{html.escape(x)}</li>" for x in estado["instrucciones"])
    js = html.escape(json.dumps(estado, ensure_ascii=False, indent=2))
    p = estado["paciente"]
    resumen = [f"Camara a {estado['marco']['altura_camara_m']} m del piso",
               f"piso libre visible: {estado['piso']['libre_visible_m2']} m²",
               f"paciente: {p['postura']} sobre {p['sobre']['nombre']}" if p else "sin persona en la foto",
               f"{len(estado['candidatos_rcp'])} zona(s) para RCP"]
    doc = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Estado del mundo</title>
<style>
:root{{--bg:#f8fafc;--fg:#0f172a;--muted:#475569;--card:#ffffff;--line:#e2e8f0;--acc:#0891b2;--warn:#b45309}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0b1220;--fg:#e2e8f0;--muted:#94a3b8;--card:#111a2e;--line:#1e293b;
--acc:#22d3ee;--warn:#fbbf24}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:24px 16px}}h1{{font-size:1.6rem;margin:0 0 4px}}
.aviso{{color:var(--warn);font-size:.9rem;margin:0 0 16px}}.chips{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}}
.chip{{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px 12px;font-size:.9rem}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin:16px 0}}
ol li{{margin:6px 0}}.grid{{display:grid;grid-template-columns:1fr;gap:16px}}
@media (min-width:900px){{.grid{{grid-template-columns:1fr 1fr}}}}img{{width:100%;border-radius:10px;display:block}}
a{{color:var(--acc)}}pre{{overflow:auto;font-size:.8rem;max-height:520px}}figcaption{{color:var(--muted);font-size:.85rem;margin-top:6px}}
</style></head><body><main>
<h1>{html.escape(titulo)}: {html.escape(str(estado['fuente']['nombre']))}</h1>
<p class="aviso">{html.escape(estado['aviso'])}</p>
<div class="chips">{''.join(f'<span class="chip">{html.escape(x)}</span>' for x in resumen)}</div>
<section class="card"><h2>Qué hacer</h2><ol>{ins}</ol></section>
<div class="grid">{figs}</div>
<details class="card"><summary>estado_del_mundo.json</summary><pre>{js}</pre></details>
</main></body></html>"""
    (carpeta / "resultado.html").write_text(doc, encoding="utf-8")
    return carpeta / "resultado.html"


def procesar(carpeta):
    carpeta = Path(carpeta)
    m = dict(np.load(carpeta / "mapas.npz", allow_pickle=False))
    info = json.loads((carpeta / "info.json").read_text()) if (carpeta / "info.json").exists() else {}
    estado, extras = construir_estado(m, info)
    err = error_proyeccion(m)
    estado["fuente"]["error_reproyeccion_px"] = round(err, 2)
    (carpeta / "estado_del_mundo.json").write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    dibujar(estado, extras, m, carpeta)
    return pagina(estado, carpeta)


if __name__ == "__main__":
    print(procesar(sys.argv[1] if len(sys.argv) > 1 else "."))
