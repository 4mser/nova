"""Fase 4 del modo departamento (parte 1): la maqueta 3D de todas las fotos juntas, para el visor y como PLY.

    python -m depto.exportar trabajo/depto/manifiesto.csv --nombre ronda_cocina
    python visor.py          # http://127.0.0.1:8765/visor/ abre el resultado más nuevo

Cada foto ya trae su nube (visor_nube.bin del núcleo, en el marco de su piso). Aquí se lleva al marco común con
la pose de poses.json y se juntan, en orden de captura: el visor la arma foto por foto (visor.json: cortes).
Sale en resultados/depto_<nombre>/: visor_nube.bin, visor.json, estado_del_mundo.json (zonas de unir.json;
el grafo llega en la Fase 4) y nube_depto.ply.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from depto import ingestar, registrar  # noqa: E402

PUNTOS_POR_FOTO = 60_000


def piso3d_a_comun(Q, R, O, M):
    """Puntos 3D del marco del piso de una foto -> marco común (z arriba, z = 0 en el piso común)."""
    P = np.asarray(Q, float).reshape(-1, 3) @ R + O
    return P @ M[:3, :3].T + M[:3, 3]


def leer_nube(carpeta):
    meta = json.loads((carpeta / "visor.json").read_text(encoding="utf-8"))
    n = meta["n"]
    buf = (carpeta / "visor_nube.bin").read_bytes()
    xyz = np.frombuffer(buf, np.float32, n * 3).reshape(n, 3)
    rgb = np.frombuffer(buf, np.uint8, n * 3, offset=n * 12).reshape(n, 3)
    cat = np.frombuffer(buf, np.uint8, n, offset=n * 15)
    return xyz, rgb, cat


def escribir_ply(ruta, xyz, rgb):
    cab = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(xyz)}\n"
           "property float x\nproperty float y\nproperty float z\n"
           "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n").encode("ascii")
    reg = np.empty(len(xyz), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("r", "u1"), ("g", "u1"), ("b", "u1")])
    reg["x"], reg["y"], reg["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    reg["r"], reg["g"], reg["b"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    with open(ruta, "wb") as f:
        f.write(cab)
        f.write(reg.tobytes())


def exportar(manifiesto, nombre, por_foto=PUNTOS_POR_FOTO):
    carpeta = RAIZ / "resultados" / f"depto_{nombre}"
    entrega = json.loads((carpeta / "poses.json").read_text(encoding="utf-8"))
    filas = ingestar.leer(manifiesto)
    rng = np.random.default_rng(0)
    xyz, rgb, cat, cortes, camaras, usadas = [], [], [], [], [], []
    for f in filas:
        nom = Path(f["foto"]).stem
        nuc = registrar.nucleo_de_foto(f, carpeta / "nucleo")
        M = np.array(entrega["fotos"][nom]["pose_camara_a_comun"])
        camaras.append([round(float(v), 3) for v in M[:3, 3]])
        if not bool(nuc["fiable"]):
            continue
        q, c, k = leer_nube(registrar.carpeta_nucleo(f))
        if len(q) > por_foto:
            idx = np.sort(rng.choice(len(q), por_foto, replace=False))
            q, c, k = q[idx], c[idx], k[idx]
        xyz.append(piso3d_a_comun(q, nuc["R"], nuc["O"], M).astype(np.float32))
        rgb.append(np.asarray(c, np.uint8))
        cat.append(np.asarray(k, np.uint8))
        cortes.append(sum(len(x) for x in xyz))
        usadas.append(nom)
    xyz, rgb, cat = np.concatenate(xyz), np.concatenate(rgb), np.concatenate(cat)
    with open(carpeta / "visor_nube.bin", "wb") as fh:
        fh.write(xyz.tobytes())
        fh.write(rgb.tobytes())
        fh.write(cat.tobytes())
    meta = {"n": int(len(xyz)), "camaras": camaras, "cortes": cortes, "fotos": usadas,
            "min": [round(float(v), 3) for v in xyz.min(0)], "max": [round(float(v), 3) for v in xyz.max(0)]}
    (carpeta / "visor.json").write_text(json.dumps(meta), encoding="utf-8")
    unir = carpeta / "unir.json"
    zonas = json.loads(unir.read_text(encoding="utf-8"))["zonas"] if unir.exists() else []
    estado = {"grafo": {"nodos": [], "aristas": []}, "candidatos_rcp": zonas,
              "instrucciones": [f"{len(usadas)} fotos unidas con las poses de MapAnything (modo {entrega['modo']}).",
                                "Los metros son de MoGe-2: todavía sin medir con huincha.",
                                "Los objetos y el grafo del mundo llegan en la Fase 4."]}
    (carpeta / "estado_del_mundo.json").write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    escribir_ply(carpeta / "nube_depto.ply", xyz, rgb)
    return {"puntos": int(len(xyz)), "fotos": len(usadas), "min": meta["min"], "max": meta["max"],
            "ply_mb": round((carpeta / "nube_depto.ply").stat().st_size / 1e6, 1)}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m depto.exportar")
    ap.add_argument("manifiesto")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--por-foto", type=int, default=PUNTOS_POR_FOTO)
    a = ap.parse_args(argv)
    print(json.dumps(exportar(a.manifiesto, a.nombre, a.por_foto)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
