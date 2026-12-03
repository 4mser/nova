"""Captura simulada de la casa HM3D: fotos fijas renderizadas desde puntos de cada pieza (no video).

    python -m publico.hm3d_fotos 00861-GLAQ4DNUx5U

Por foto (trabajo/hm3d/<escena>_fotos/<nombre>): foto.jpg (malla con textura), profundidad.npy (z de la cámara en m,
float16), instancia.png (id del objeto anotado por píxel, uint16; 0 = sin objeto) e info.json (K, pose cámara → mundo
en ejes OpenCV, pieza, planta). La instancia sale de la malla semántica renderizada con muestreo de textura al
vecino más cercano y sin luz: cada color es exacto y se busca en la paleta del .semantic.txt.

Puntos de captura: en lo libre de cada pieza (grilla de publico.hm3d), el más lejano de los obstáculos y otros a ≥
SEPARACION m, hasta POR_PIEZA; en cada uno, 4 fotos (rumbos 0, 90, 180 y 270°) a ALTURA m y CABECEO grados.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

ANCHO, ALTO, FOV_X = 960, 720, 70.0
ALTURA, CABECEO, RUMBOS = 1.45, -25.0, (0, 90, 180, 270)
POR_PIEZA, SEPARACION, MARGEN = 3, 1.6, 0.35
GL_NEAREST = 9728


def K_de(ancho=ANCHO, alto=ALTO, fov_x=FOV_X):
    f = ancho / 2 / math.tan(math.radians(fov_x) / 2)
    return np.array([[f, 0, ancho / 2], [0, f, alto / 2], [0, 0, 1.0]])


def pose_gl(x, y, z, rumbo, cabeceo):
    a, b = math.radians(rumbo), math.radians(cabeceo)
    adelante = np.array([math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)])
    der = np.cross(adelante, [0, 0, 1.0])
    der /= np.linalg.norm(der)
    arriba = np.cross(der, adelante)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = der, arriba, -adelante, [x, y, z]
    return T


def gl_a_cv(T):
    S = np.diag([1.0, -1.0, -1.0, 1.0])
    return T @ S


def puntos_de_captura(libre, reg, j, g, celda):
    m = libre & (reg == j)
    if m.sum() < 20:
        return []
    d = ndimage.distance_transform_edt(m) * celda
    elegidos = []
    orden = np.argsort(-d.ravel())
    for k in orden:
        if d.flat[k] < MARGEN or len(elegidos) >= POR_PIEZA:
            break
        iy, ix = np.unravel_index(k, d.shape)
        x, y = g.centro(ix, iy)
        if all(math.hypot(x - a, y - b) >= SEPARACION for a, b in elegidos):
            elegidos.append((float(x), float(y)))
    return elegidos


def escena_pyrender(glb, nearest=False):
    import pyrender
    import trimesh
    tm = trimesh.load(glb)
    sc = pyrender.Scene.from_trimesh_scene(tm, ambient_light=[1.0, 1.0, 1.0], bg_color=[0, 0, 0, 0])
    if nearest:
        for nodo in sc.mesh_nodes:
            for prim in nodo.mesh.primitives:
                t = getattr(prim.material, "baseColorTexture", None)
                if t is not None:
                    t.sampler = pyrender.Sampler(magFilter=GL_NEAREST, minFilter=GL_NEAREST)
    return sc


def main(argv=None):
    import pyrender
    from publico import hm3d
    ap = argparse.ArgumentParser(prog="python -m publico.hm3d_fotos")
    ap.add_argument("escena")
    a = ap.parse_args(argv)
    v = hm3d.verdad(a.escena)
    carpeta = hm3d.DATOS / a.escena
    nombre = a.escena.split("-", 1)[1]
    obj = hm3d.leer_semantica(carpeta)
    lut = {int(o["hex"], 16): k for k, o in obj.items()}
    salida = hm3d.DATOS.parent / f"{a.escena.split('-')[0]}_fotos"
    salida.mkdir(parents=True, exist_ok=True)
    z0 = float(np.percentile(hm3d.nube(a.escena)[0][:, 2][np.isin(hm3d.nube(a.escena)[2], [
        k for k, o in obj.items() if hm3d.categoria(o["clase"]) == 1])], 1))
    nombre_reg = {p["region"]: p["nombre"] for p in v["piezas"]}

    capturas = []
    for i, gr in v["grillas"].items():
        for j, r in enumerate(gr["regs"], start=1):
            for x, y in puntos_de_captura(gr["libre"], gr["reg"], j, gr["g"], 0.05):
                capturas.append({"planta": i, "pieza": nombre_reg[r], "x": x, "y": y, "z_piso": gr["zp"]})
    print(len(capturas), "puntos de captura,", len(capturas) * len(RUMBOS), "fotos", flush=True)

    K = K_de()
    cam = pyrender.IntrinsicsCamera(K[0, 0], K[1, 1], K[0, 2], K[1, 2], znear=0.05, zfar=40)
    r = pyrender.OffscreenRenderer(ANCHO, ALTO)
    indice = []
    for pasada, glb, nearest in (("color", f"{nombre}.glb", False), ("semantica", f"{nombre}.semantic.glb", True)):
        sc = escena_pyrender(carpeta / glb, nearest)
        nodo_cam = sc.add(cam)
        en_paleta = []
        for c_i, c in enumerate(capturas):
            for rumbo in RUMBOS:
                nom = f"hm_{a.escena.split('-')[0]}_p{c['planta']}_{c_i:03d}_{rumbo:03d}"
                d = salida / nom
                d.mkdir(exist_ok=True)
                # la malla está en metros con su propio cero; el piso de la planta está en z_piso + z0
                T = pose_gl(c["x"], c["y"], c["z_piso"] + z0 + ALTURA, rumbo, CABECEO)
                sc.set_pose(nodo_cam, T)
                col, dep = r.render(sc, flags=pyrender.RenderFlags.FLAT)
                if pasada == "color":
                    Image.fromarray(col[:, :, :3]).save(d / "foto.jpg", quality=92)
                    np.save(d / "profundidad.npy", dep.astype(np.float16))
                    Tcv = gl_a_cv(T)
                    Tcv[2, 3] -= z0
                    info = {"escena": a.escena, "planta": c["planta"], "pieza": c["pieza"], "rumbo": rumbo,
                            "cabeceo": CABECEO, "altura_m": ALTURA, "K": K.tolist(),
                            "pose_camara_a_mundo_cv": Tcv.tolist(), "z_piso_planta": c["z_piso"],
                            "origen": "render HM3D (verdad), licencia académica de Matterport"}
                    (d / "info.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
                    indice.append({"foto": nom, **{k: info[k] for k in ("planta", "pieza", "rumbo")}})
                else:
                    clave = (col[:, :, 0].astype(np.int64) << 16) | (col[:, :, 1].astype(np.int64) << 8) | col[:, :, 2]
                    inst = np.zeros(clave.shape, np.uint16)
                    for val in np.unique(clave):
                        k = lut.get(int(val))
                        if k:
                            inst[clave == val] = k
                    valido = dep > 0
                    en_paleta.append(float((inst[valido] > 0).mean()) if valido.any() else 1.0)
                    Image.fromarray(inst).save(d / "instancia.png")
        if pasada == "semantica":
            print("píxeles con color de la paleta: mediana", round(float(np.median(en_paleta)), 4),
                  "mínimo", round(float(np.min(en_paleta)), 4), flush=True)
    r.delete()
    (salida / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=0), encoding="utf-8")
    print("listo:", salida, len(indice), "fotos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
