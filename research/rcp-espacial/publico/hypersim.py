"""Apple Hypersim -> el formato del núcleo, para probar el modo departamento con datos públicos.

    python -m publico.hypersim bajar    ai_050_003
    python -m publico.hypersim preparar ai_050_003 --nombre hs_050_003 --piezas cam_00=living,cam_02=dormitorio

Hypersim (CC BY-SA 3.0, github.com/apple/ml-hypersim) son escenas interiores sintéticas fotorrealistas de 1024×768
con verdad de terreno por cuadro: distancia al centro óptico en metros, etiqueta NYU40 e id de instancia por píxel,
y pose de la cámara. Los cuadros de una trayectoria quedan a ~1 m entre sí: son vistas sueltas, no video.

Modo «verdad» (este módulo): la profundidad y las etiquetas de la verdad de terreno entran al núcleo en lugar de
MoGe-2 y Mask2Former, y las poses verdaderas en lugar de MapAnything. Sirve para separar los errores del algoritmo
(fusión, ids, piezas) de los de percepción. El modo con redes usa las mismas fotos (tonemap.jpg) en Kaggle.
Ojo: Hypersim está en el entrenamiento de MoGe-2 (tabla A.1 de arXiv 2507.02546), así que MoGe-2 aquí rinde mejor
que en un depto real.

Convenciones
- Hypersim: cámara de OpenGL (x derecha, y arriba, z hacia atrás); `camera_keyframe_orientations` lleva cámara ->
  mundo; posiciones en unidades del modelo (× meters_per_asset_unit). El mundo tiene z arriba.
- Núcleo: cámara de OpenCV (x derecha, y abajo, z adelante), puntos en metros (mapas.npz como el de Kaggle).
- `depth_meters` es la distancia euclidiana al centro óptico, no la z de la cámara (README de Hypersim).
"""
import argparse
import csv
import io
import json
import math
import shutil
import struct
import sys
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

URL = "https://docs-assets.developer.apple.com/ml-research/datasets/hypersim/v1/scenes/{}.zip"
URL_PARAMS = ("https://raw.githubusercontent.com/apple/ml-hypersim/main/contrib/mikeroberts3000/"
              "metadata_camera_parameters.csv")
DATOS = RAIZ / "trabajo" / "hypersim"
FOV_X = math.radians(60.0)

NYU40 = {1: "wall", 2: "floor", 3: "cabinet", 4: "bed", 5: "chair", 6: "sofa", 7: "table", 8: "door", 9: "window",
         10: "bookshelf", 11: "picture", 12: "counter", 13: "blinds", 14: "desk", 15: "shelves", 16: "curtain",
         17: "dresser", 18: "pillow", 19: "mirror", 20: "floor mat", 21: "clothes", 22: "ceiling", 23: "books",
         24: "refridgerator", 25: "television", 26: "paper", 27: "towel", 28: "shower curtain", 29: "box",
         30: "whiteboard", 31: "person", 32: "night stand", 33: "toilet", 34: "sink", 35: "lamp", 36: "bathtub",
         37: "bag", 38: "otherstructure", 39: "otherfurniture", 40: "otherprop"}
# NYU40 -> el nombre ADE20K que entiende estado_mundo.categoria (Mask2Former entrega nombres ADE20K)
NOMBRE_ADE = {1: "wall", 2: "floor", 3: "cabinet", 4: "bed", 5: "chair", 6: "sofa", 7: "table", 8: "door",
              9: "windowpane", 10: "bookcase", 11: "painting", 12: "counter", 13: "blind", 14: "desk", 15: "shelf",
              16: "curtain", 17: "chest of drawers", 18: "pillow", 19: "mirror", 20: "rug", 21: "apparel",
              22: "ceiling", 23: "book", 24: "refrigerator", 25: "television receiver", 26: "paper", 27: "towel",
              28: "curtain", 29: "box", 30: "bulletin board", 31: "person", 32: "chest of drawers", 33: "toilet",
              34: "sink", 35: "lamp", 36: "bathtub", 37: "bag", 38: "otherstructure", 39: "otherfurniture",
              40: "otherprop"}


# ---------------------------------------------------------------- geometría (sin E/S)

def intrinsecos_px(ancho, alto, fov_x=FOV_X):
    """K en píxeles de una cámara estenopeica con píxeles cuadrados y el centro en el medio."""
    f = (ancho / 2) / math.tan(fov_x / 2)
    return np.array([[f, 0.0, ancho / 2], [0.0, f, alto / 2], [0.0, 0.0, 1.0]])


def puntos_camara(dist, K):
    """Distancia euclidiana al centro óptico (H, W) -> puntos (H, W, 3) en la cámara de OpenCV."""
    H, W = dist.shape
    u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    rayo = np.stack([u, v, np.ones_like(u)], -1) @ np.linalg.inv(np.asarray(K, float)).T    # con la inclinación
    rayo /= np.linalg.norm(rayo, axis=-1, keepdims=True)
    return rayo * np.asarray(dist, np.float64)[..., None]


def normales(P):
    """Normales por diferencias centradas, unitarias y orientadas hacia la cámara (n·p < 0); 0 donde no hay datos."""
    dx = np.zeros_like(P)
    dy = np.zeros_like(P)
    dx[:, 1:-1] = P[:, 2:] - P[:, :-2]
    dy[1:-1] = P[2:] - P[:-2]
    n = np.cross(dy, dx)
    k = np.linalg.norm(n, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        n = np.where(k > 0, n / k, 0.0)
    signo = np.where((n * P).sum(-1, keepdims=True) > 0, -1.0, 1.0)
    n = n * signo
    return np.nan_to_num(n, nan=0.0)


def matriz_rayos(M_cam_from_uv, ancho, alto):
    """A (3×3): píxel homogéneo (columna + 0,5, fila + 0,5, 1) -> rayo en la cámara de OpenCV.

    Hypersim da M_cam_from_uv: (u, v, 1) -> rayo en su cámara de OpenGL, con u de -1 (izquierda) a 1 y v de -1
    (abajo) a 1. En algunas escenas su tercera fila no es (0, 0, -1): el plano de la imagen está inclinado."""
    S = np.array([[2.0 / ancho, 0.0, -1.0], [0.0, -2.0 / alto, 1.0], [0.0, 0.0, 1.0]])
    return np.diag([1.0, -1.0, -1.0]) @ np.asarray(M_cam_from_uv, float) @ S


def descomponer_rayos(A):
    """A = R · K⁻¹ (salvo escala) con K triangular superior (K[2, 2] = 1) y R una rotación (RQ de A⁻¹).

    Con la cámara girada por R los rayos son exactamente K⁻¹·píxel: el núcleo recibe una cámara estenopeica."""
    B = np.linalg.inv(A)
    Q, Rr = np.linalg.qr(np.flipud(B).T)          # RQ de B a partir de QR (B = K · Rq)
    K = np.flipud(np.fliplr(Rr.T))
    Rq = np.flipud(Q.T)
    D = np.diag(np.sign(np.diag(K)))              # diagonal positiva
    K, Rq = K @ D, D @ Rq
    if np.linalg.det(Rq) < 0:
        Rq = -Rq
        K = -K
    K = K / K[2, 2]
    return K, Rq.T


def pose_opencv(R_gl, t):
    """Cámara de Hypersim (OpenGL, cámara -> mundo) -> pose 4×4 cámara -> mundo con la cámara de OpenCV."""
    T = np.eye(4)
    T[:3, :3] = np.asarray(R_gl, float) @ np.diag([1.0, -1.0, -1.0])
    T[:3, 3] = t
    return T


def a_mapas(rgb, dist, sem, K):
    """Un cuadro de Hypersim -> el dict de mapas.npz que deja el kernel de Kaggle (kaggle_modelos.py)."""
    H, W = dist.shape
    dist = np.asarray(dist, np.float64)
    valido = np.isfinite(dist) & (dist > 0)
    P = puntos_camara(np.where(valido, dist, 0.0), K)
    P[~valido] = np.nan
    N = normales(np.where(valido[..., None], P, np.nan))
    N[~valido] = 0.0
    lab = np.where(np.asarray(sem) > 0, sem, -1).astype(np.int16)
    presentes = sorted(int(k) for k in np.unique(lab) if k > 0)
    intr = np.array([[K[0, 0] / W, 0, K[0, 2] / W], [0, K[1, 1] / H, K[1, 2] / H], [0, 0, 1]], np.float32)
    return {"rgb": np.asarray(rgb, np.uint8), "puntos": P.astype(np.float32), "normales": N.astype(np.float16),
            "valido": valido, "intrinsecos": intr, "etiquetas": lab,
            "nombres_clases": np.array(json.dumps({str(k): NOMBRE_ADE[k] for k in presentes})),
            "mascara_personas": np.zeros((H, W), bool)}


# ---------------------------------------------------------------- bajar (rangos HTTP sobre el zip de 10 GB)

class _Remoto(io.RawIOBase):
    def __init__(self, url):
        self.url, self.pos = url, 0
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as r:
            self.tam = int(r.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.tam + off
        return self.pos

    def readinto(self, b):
        if self.pos >= self.tam or len(b) == 0:
            return 0
        datos = _rango(self.url, self.pos, min(self.tam, self.pos + len(b)) - 1)
        b[:len(datos)] = datos
        self.pos += len(datos)
        return len(datos)


def _rango(url, a, b):
    req = urllib.request.Request(url, headers={"Range": f"bytes={a}-{b}"})
    for intento in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except OSError:
            if intento == 3:
                raise
    return b""


def _miembro(url, i):
    n = len(i.orig_filename.encode())
    cab = _rango(url, i.header_offset, i.header_offset + 29 + n + 4096 + i.compress_size)
    if struct.unpack("<I", cab[:4])[0] != 0x04034B50:
        raise ValueError(f"cabecera local inválida en {i.filename}")
    n_nombre, n_extra = struct.unpack("<HH", cab[26:30])
    datos = cab[30 + n_nombre + n_extra:30 + n_nombre + n_extra + i.compress_size]
    out = datos if i.compress_type == 0 else zlib.decompress(datos, -15)
    if len(out) != i.file_size or zlib.crc32(out) != i.CRC:
        raise ValueError(f"CRC malo en {i.filename}")
    return out


TIPOS = ("final_preview+tonemap.jpg", "geometry_hdf5+.depth_meters.hdf5", "geometry_hdf5+.semantic.hdf5",
         "geometry_hdf5+.semantic_instance.hdf5")


def bajar(escena, patrones=("_detail/",) + TIPOS, destino=DATOS, hilos=8):
    """Baja solo los miembros del zip cuyo nombre contiene todos los fragmentos de algún patrón ('a+b')."""
    url = URL.format(escena)
    z = zipfile.ZipFile(io.BufferedReader(_Remoto(url), buffer_size=1 << 20))
    pats = [p.split("+") for p in patrones]
    sel = [i for i in z.infolist() if any(all(f in i.filename for f in p) for p in pats)]
    falta = [i for i in sel if not (Path(destino) / i.filename).exists()]
    print(f"{escena}: {len(sel)} archivos, faltan {len(falta)} ({sum(i.compress_size for i in falta) / 1e6:.0f} MB)")

    def uno(i):
        ruta = Path(destino) / i.filename
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_name(ruta.name + ".part")
        tmp.write_bytes(_miembro(url, i))
        tmp.replace(ruta)

    with ThreadPoolExecutor(hilos) as ex:
        list(ex.map(uno, falta))
    params = Path(destino) / "metadata_camera_parameters.csv"
    if not params.exists():
        urllib.request.urlretrieve(URL_PARAMS, params)
    return len(falta)


# ---------------------------------------------------------------- leer una escena bajada

def _h5(ruta):
    import h5py
    with h5py.File(ruta, "r") as f:
        return f["dataset"][()]


def metros_por_unidad(escena, datos=DATOS):
    texto = (Path(datos) / escena / "_detail" / "metadata_scene.csv").read_text()
    return float(texto.split("meters_per_asset_unit,")[1].split()[0])


def camara_escena(escena, ancho=1024, alto=768, datos=DATOS):
    """(K en píxeles, R): la cámara estenopeica exacta de la escena y el giro de su marco respecto de la cámara
    de OpenCV de Hypersim (descomponer_rayos). El 26-11, suponer 60° centrados dejó en ai_050_003 errores de
    1,5° en los bordes (mediana 1,5-4,8 cm contra position.hdf5)."""
    with open(Path(datos) / "metadata_camera_parameters.csv", encoding="utf-8") as f:
        fila = next(r for r in csv.DictReader(f) if r["scene_name"] == escena)
    M = np.array([[float(fila[f"M_cam_from_uv_{i}{j}"]) for j in range(3)] for i in range(3)])
    return descomponer_rayos(matriz_rayos(M, ancho, alto))


def poses(escena, cam, datos=DATOS, giro=None):
    """{cuadro: pose 4×4 cámara (OpenCV) -> mundo en metros}. Con `giro` (R de camara_escena), la pose es la de
    la cámara girada, la que tiene los rayos K⁻¹·píxel."""
    d = Path(datos) / escena / "_detail" / cam
    mpa = metros_por_unidad(escena, datos)
    R = _h5(d / "camera_keyframe_orientations.hdf5")
    t = _h5(d / "camera_keyframe_positions.hdf5") * mpa
    idx = _h5(d / "camera_keyframe_frame_indices.hdf5")
    G = np.eye(4)
    if giro is not None:
        G[:3, :3] = giro
    return {int(k): pose_opencv(R[i], t[i]) @ G for i, k in enumerate(idx)}


def cuadro(escena, cam, k, datos=DATOS):
    """(rgb, distancia en m, etiqueta NYU40, id de instancia) de un cuadro."""
    from PIL import Image
    base = Path(datos) / escena / "images"
    rgb = np.asarray(Image.open(base / f"scene_{cam}_final_preview" / f"frame.{k:04d}.tonemap.jpg").convert("RGB"))
    g = base / f"scene_{cam}_geometry_hdf5"
    return (rgb, _h5(g / f"frame.{k:04d}.depth_meters.hdf5").astype(np.float32),
            _h5(g / f"frame.{k:04d}.semantic.hdf5"), _h5(g / f"frame.{k:04d}.semantic_instance.hdf5"))


def cuadros_disponibles(escena, cam, datos=DATOS):
    g = Path(datos) / escena / "images" / f"scene_{cam}_geometry_hdf5"
    return sorted(int(p.name.split(".")[1]) for p in g.glob("frame.*.depth_meters.hdf5"))


def nombre_foto(escena, cam, k):
    return f"hs_{escena}_{cam}_{k:04d}"


# ---------------------------------------------------------------- preparar: núcleo por foto, manifiesto y poses

PUNTOS_VISOR = 60_000          # lo que usa depto.exportar por foto


def mapas_de_foto(info, datos=DATOS):
    """mapas.npz de una foto del modo verdad, recalculado desde Hypersim (no se guarda: 13 MB por foto)."""
    K, _ = camara_escena(info["escena"], datos=datos)
    rgb, dist, sem, inst = cuadro(info["escena"], info["cam"], info["cuadro"], datos)
    return a_mapas(rgb, dist, sem, K), inst


def nucleo_foto(carpeta, m, info, cache):
    """El núcleo de una foto sin figuras: caché del modo departamento, nube del visor y estado_del_mundo.json."""
    import estado_mundo as em
    from depto import registrar
    estado, ex = em.construir_estado(m, info)
    registrar.guardar_nucleo(cache, estado, ex)
    camara = np.array([[0.0, 0.0, estado["marco"]["altura_camara_m"]]])
    estado["grafo"] = em.grafo_escena(estado, camara)
    v = ex["valido"]
    em.exportar_visor(carpeta, ex["Q"][v], m["rgb"][v], ex["cat"][v], camara, max_puntos=PUNTOS_VISOR)
    (carpeta / "estado_del_mundo.json").write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    return estado


def preparar(escena, nombre, piezas, paso=1, datos=DATOS, forzar=False):
    """piezas: {cam: nombre de pieza}. Escribe resultados/<foto>/ (info.json, nube del visor, estado_del_mundo.json;
    sin mapas.npz, que se recalcula con mapas_de_foto), el caché del núcleo en resultados/depto_<nombre>/nucleo/,
    trabajo/hypersim/<nombre>/manifiesto.csv con las fotos copiadas, y resultados/depto_<nombre>/poses.json con
    las poses verdaderas llevadas al marco común del piso (depto.registro.marco_comun, como MapAnything).
    Las fotos sin ningún plano de piso quedan fuera del manifiesto, pero con su pose en poses.json (sin_piso)."""
    from depto import ingestar, registrar
    from depto import registro as rg
    K, giro = camara_escena(escena, datos=datos)
    fov = 2 * math.atan(512.0 / K[0, 0])
    salida = DATOS / nombre
    (salida / "fotos").mkdir(parents=True, exist_ok=True)
    filas, Ts, sin_piso = [], [], {}
    for cam, pieza in piezas.items():
        P = poses(escena, cam, datos, giro=giro)
        for k in cuadros_disponibles(escena, cam, datos)[::paso]:
            if k not in P:
                continue
            nom = nombre_foto(escena, cam, k)
            carpeta = RAIZ / "resultados" / nom
            cache = RAIZ / "resultados" / f"depto_{nombre}" / "nucleo" / f"{nom}.npz"
            info = {"nombre": nom, "modelo_geometria": "verdad Hypersim (depth_meters)",
                    "segmentador": "verdad Hypersim (NYU40 -> ADE20K)", "fov_x_dado": round(math.degrees(fov), 2),
                    "escena": escena, "cam": cam, "cuadro": k}
            if forzar or not (cache.exists() or (carpeta / "sin_piso.txt").exists()):
                carpeta.mkdir(parents=True, exist_ok=True)
                (carpeta / "info.json").write_text(json.dumps(info), encoding="utf-8")
                m, _ = mapas_de_foto(info, datos)
                try:
                    nucleo_foto(carpeta, m, info, cache)
                except RuntimeError as e:        # ajustar_piso no encontró ningún plano: la foto no aporta grilla
                    (carpeta / "sin_piso.txt").write_text(str(e), encoding="utf-8")
            if (carpeta / "sin_piso.txt").exists():
                sin_piso[nom] = {"pieza": pieza, "T": P[k]}   # sus objetos sí sirven, con la pose
                continue
            src = datos / escena / "images" / f"scene_{cam}_final_preview" / f"frame.{k:04d}.tonemap.jpg"
            dst = salida / "fotos" / f"{nom}.jpg"
            if not dst.exists():
                shutil.copyfile(src, dst)
            filas.append({"foto": f"fotos/{nom}.jpg", "pieza": pieza, "punto": f"{cam}_{k:04d}", "es_puerta": False,
                          "rumbo": None, "cabeceo": None, "fov_x": round(math.degrees(fov), 2), "focal35": None,
                          "sesion": escena, "ancho": 1024, "alto": 768, "origen": "hypersim"})
            Ts.append(P[k])
    ingestar.escribir(filas, salida / "manifiesto.csv", forzar=True)
    filas = ingestar.leer(salida / "manifiesto.csv")
    carpeta = RAIZ / "resultados" / f"depto_{nombre}"
    carpeta.mkdir(parents=True, exist_ok=True)
    nucs = [registrar.nucleo_de_foto(f, carpeta / "nucleo") for f in filas]
    pisos = [(n["R"][2], float(n["altura"])) if bool(n["fiable"]) else None for n in nucs]
    Ts = np.array(Ts)
    marco = rg.marco_comun(Ts, pisos)
    cams = rg.camaras_en_comun(Ts, marco)
    fotos = {Path(f["foto"]).stem: {"pose_camara_a_comun": registrar.pose_comun(T, marco).round(6).tolist(),
                                    "altura_m": round(c["altura"], 3), "rumbo": round(c["rumbo"], 2),
                                    "angulo_piso_grados": None if a is None else round(a, 2)}
             for f, T, c, a in zip(filas, Ts, cams, marco["angulos_piso"])}
    for nom, d in sin_piso.items():
        fotos[nom] = {"pose_camara_a_comun": registrar.pose_comun(d["T"], marco).round(6).tolist(),
                      "pieza": d["pieza"], "sin_piso": True}
    ang = [a for a in marco["angulos_piso"] if a is not None]
    entrega = {"modo": "verdad", "fuente": f"Hypersim {escena}, poses verdaderas",
               "calidad": {"pisos_usados": marco["n_pisos"], "fotos": len(filas), "fotos_sin_piso": len(sin_piso),
                           "angulo_piso_max": max(ang) if ang else None,
                           "angulo_piso_mediana": float(np.median(ang)) if ang else None},
               "mundo_a_comun": {"Rg": marco["Rg"].tolist(), "o": marco["o"].tolist()},
               "fotos": fotos}
    (carpeta / "poses.json").write_text(json.dumps(entrega, indent=1, default=float), encoding="utf-8")
    return salida / "manifiesto.csv", entrega


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m publico.hypersim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bajar")
    b.add_argument("escena")
    p = sub.add_parser("preparar")
    p.add_argument("escena")
    p.add_argument("--nombre", required=True)
    p.add_argument("--piezas", required=True, help="cam_00=living,cam_02=dormitorio")
    p.add_argument("--paso", type=int, default=1)
    p.add_argument("--forzar", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "bajar":
        bajar(a.escena)
        return 0
    piezas = dict(x.split("=", 1) for x in a.piezas.split(","))
    manifiesto, entrega = preparar(a.escena, a.nombre, piezas, a.paso, forzar=a.forzar)
    print(manifiesto)
    print(json.dumps(entrega["calidad"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
