"""Mapa en vivo, visto desde arriba: une las grillas del piso de cada foto (libre, ocupado, peligro).

Version 0, para la ronda de girar en el lugar. Cada foto ya trae su grilla en el marco de su piso (estado_mundo:
la camara sobre el origen mirando hacia +y, z arriba), con la gravedad y la altura resueltas por su propio piso.
Lo unico que falta para juntarlas es el giro entre fotos, y ese lo da el giroscopio del celular (el rumbo de
cada foto). Se supone que giras el cuerpo con el celular unos 30 cm delante del eje: la camara recorre un arco.

Limites (dichos, no tapados): el rumbo del giroscopio deriva ~1 grado por minuto y el radio de 30 cm es una
suposicion; los errores pueden ser de 10-20 cm. Se corrige uniendo las fotos por imagen (MapAnything), despues.
Al unir, lo ocupado gana a lo libre (para RCP es mejor decir "no se puede" que mandar a alguien contra un mueble).
"""
import base64
import math

import numpy as np

CELDA = 0.05
RADIO = 0.30          # m del eje del cuerpo a la camara al girar en el lugar
DESCONOCIDO, LIBRE, OCUPADO, PELIGRO = 0, 1, 2, 3
MAX_LADO = 8.0        # m desde la primera foto


def _rot(rumbo):
    """Girar `rumbo` grados a la derecha (horario visto desde arriba) en el marco x derecha, y adelante."""
    a = math.radians(rumbo)
    return np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])


def posicion_camara(rumbo, radio=RADIO):
    """Camara de una toma girada `rumbo` grados respecto de la primera, girando el cuerpo en el lugar."""
    eje = np.array([0.0, -radio])
    return tuple(eje + _rot(rumbo) @ np.array([0.0, radio]))


def al_mapa(xy, rumbo, radio=RADIO):
    """Puntos (N, 2) del marco del piso de una toma -> marco del mapa (el de la primera foto)."""
    return np.asarray(xy, float) @ _rot(rumbo).T + np.array(posicion_camara(rumbo, radio))


def _centros(g):
    """Cuatro sub-puntos por celda marcada, para que al girar no queden hoyos."""
    salida = {}
    for clave in ("libre", "ocupado", "peligro"):
        iy, ix = np.nonzero(g[clave])
        if len(ix) == 0:
            salida[clave] = np.zeros((0, 2))
            continue
        sub = np.array([[0.25, 0.25], [0.75, 0.25], [0.25, 0.75], [0.75, 0.75]])
        x = g["x0"] + (ix[:, None] + sub[None, :, 0]) * CELDA
        y = g["y0"] + (iy[:, None] + sub[None, :, 1]) * CELDA
        salida[clave] = np.stack([x.ravel(), y.ravel()], 1)
    return salida


def fusionar(tomas, radio=RADIO, buscar_zonas=True):
    """tomas: [{"rumbo": grados relativos al giroscopio, "grilla": dict o None (aun sin procesar)}]."""
    r0 = tomas[0]["rumbo"] if tomas else 0.0
    camaras, puntos = [], {"libre": [], "ocupado": [], "peligro": []}
    for t in tomas:
        rel = float((t["rumbo"] - r0 + 180) % 360 - 180)
        cx, cy = posicion_camara(rel, radio)
        camaras.append({"x": round(float(cx), 3), "y": round(float(cy), 3), "rumbo": rel,
                        "procesada": t.get("grilla") is not None})
        if t.get("grilla") is not None:
            for clave, xy in _centros(t["grilla"]).items():
                if len(xy):
                    puntos[clave].append(al_mapa(xy, rel, radio))
    todos = [p for lista in puntos.values() for p in lista] + [np.array([[c["x"], c["y"]] for c in camaras] or
                                                                         [[0.0, 0.0]])]
    xy = np.concatenate(todos)
    lo = np.maximum(np.floor((xy.min(0) - 0.5) / CELDA) * CELDA, -MAX_LADO)
    hi = np.minimum(np.ceil((xy.max(0) + 0.5) / CELDA) * CELDA, MAX_LADO)
    nx, ny = int(round((hi[0] - lo[0]) / CELDA)), int(round((hi[1] - lo[1]) / CELDA))

    def marcar(lista):
        m = np.zeros((ny, nx), bool)
        for p in lista:
            ix = np.floor((p[:, 0] - lo[0]) / CELDA).astype(int)
            iy = np.floor((p[:, 1] - lo[1]) / CELDA).astype(int)
            ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
            m[iy[ok], ix[ok]] = True
        return m

    libre, ocupado, peligro = marcar(puntos["libre"]), marcar(puntos["ocupado"]), marcar(puntos["peligro"])
    cod = np.full((ny, nx), DESCONOCIDO, np.uint8)
    cod[libre] = LIBRE
    cod[ocupado] = OCUPADO
    cod[peligro] = PELIGRO
    zonas = []
    if buscar_zonas and (cod == LIBRE).any():
        import estado_mundo as em
        grilla = em.Grilla.__new__(em.Grilla)
        grilla.x0, grilla.y0, grilla.nx, grilla.ny = float(lo[0]), float(lo[1]), nx, ny
        zonas = em.buscar_zonas(cod == LIBRE, grilla, [0.0, 0.0], peligro)
    return {"celda": CELDA, "x0": float(lo[0]), "y0": float(lo[1]), "nx": nx, "ny": ny,
            "codigos": base64.b64encode(cod.tobytes()).decode(), "camaras": camaras,
            "fotos_en_mapa": sum(c["procesada"] for c in camaras), "zonas": zonas,
            "libre_m2": round(float((cod == LIBRE).sum()) * CELDA ** 2, 2),
            "nota": "giro por giroscopio + radio de 30 cm supuesto; se afina al unir las fotos por imagen"}


def unir_nubes(tomas, radio=RADIO):
    """La maqueta 3D: la nube de cada foto procesada, girada por su rumbo como su grilla en `fusionar`.

    tomas: [{"rumbo", "nube": {"xyz" (N, 3) en el marco del piso de esa foto, "rgb" (N, 3) uint8} o None}].
    Devuelve None si no hay ninguna, o {"n", "bytes"}: xyz float32 (marco del mapa, z arriba) y despues rgb uint8.
    """
    r0 = tomas[0]["rumbo"] if tomas else 0.0
    xyz, rgb = [], []
    for t in tomas:
        if t.get("nube") is None:
            continue
        rel = float((t["rumbo"] - r0 + 180) % 360 - 180)
        q = np.asarray(t["nube"]["xyz"], np.float32)
        xyz.append(np.column_stack([al_mapa(q[:, :2], rel, radio), q[:, 2]]).astype(np.float32))
        rgb.append(np.asarray(t["nube"]["rgb"], np.uint8))
    if not xyz:
        return None
    xyz, rgb = np.concatenate(xyz), np.concatenate(rgb)
    return {"n": len(xyz), "bytes": xyz.tobytes() + rgb.tobytes()}
