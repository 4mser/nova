"""Tablas medidas del documento, generadas desde los datos de la vuelta del 25-11 (sin redes: solo numpy).

    python docs/diagrama/gen_cifras.py      # desde la raiz del repo; escribe docs/diagrama/gen/tab_*.tex

- tab_vuelta.tex: para cada foto, la meta de rumbo que daba el planificador con las fotos anteriores y el rumbo
  con que se saco (paso 5 del documento).
- tab_gravedad.tex: el cabeceo que midio el celular contra el que implica el piso ajustado, -asin(n_z) en el marco
  OpenCV (pasos 3 y 18).
Ninguna cifra medida del documento va a mano: salen de aqui.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = Path(__file__).resolve().parent / "gen"
SESION = "retq9642"
sys.path.insert(0, str(RAIZ))
import estado_mundo as em  # noqa: E402
import planificador as pl  # noqa: E402


def coma(x, d=1):
    return f"{x:.{d}f}".replace(".", "{,}").replace("-", "$-$")


def fotos_de_la_vuelta():
    lados = sorted((RAIZ / "fotos").glob("vivo_*.json"))
    infos = [json.loads(p.read_text(encoding="utf-8")) for p in lados]
    return [i for i in infos if i.get("sesion") == SESION]


def normal_del_piso(nombre):
    m = dict(np.load(RAIZ / "resultados" / Path(nombre).stem / "mapas.npz", allow_pickle=True))
    P = m["puntos"].astype(np.float64)
    N = m["normales"].astype(np.float64)
    H, W = P.shape[:2]
    valido = m["valido"] & np.isfinite(P).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    lab = m["etiquetas"].astype(int)
    cat = np.zeros((H, W), np.int8)
    for k, v in nombres.items():
        cat[lab == k] = em.CAT[em.categoria(v)]
    hay_normales = bool(np.mean(np.abs(N[valido]).sum(-1) > 0.5) > 0.5)
    n, d, metodo, _, _ = em.ajustar_piso(P, N, cat, valido, hay_normales)
    return n / np.linalg.norm(n), d, metodo


def hora(nombre):
    t = Path(nombre).stem.split("_")[2]
    return f"{t[:2]}:{t[2:4]}:{t[4:6]}"


def main():
    fotos = fotos_de_la_vuelta()
    SALIDA.mkdir(exist_ok=True)

    filas = []
    for k, f in enumerate(fotos):
        if k == 0:
            meta, dif = "--", "--"
        else:
            g = pl.siguiente([x["rumbo"] for x in fotos[:k]], [x["cabeceo"] for x in fotos[:k]], f["fov_x"])
            meta = coma(g["rumbo"])
            dif = coma((f["rumbo"] - g["rumbo"] + 180) % 360 - 180)
        filas.append(f"{k + 1} & {hora(f['nombre'])} & {meta} & {coma(f['rumbo'])} & {dif} & {coma(f['cabeceo'])} \\\\")
    (SALIDA / "tab_vuelta.tex").write_text("\n".join(filas) + "\n", encoding="utf-8")

    filas = []
    for k, f in enumerate(fotos):
        n, d, metodo = normal_del_piso(f["nombre"])
        cab_plano = math.degrees(-math.asin(n[2]))
        alabeo = math.degrees(math.asin(n[0]))
        metodo = "etiquetas" if metodo.startswith("etiquetas") else "geometría"
        filas.append(f"{k + 1} & {metodo} & {coma(d, 2)} & {coma(f['cabeceo'])} & {coma(cab_plano)} & "
                     f"{coma(abs(f['cabeceo'] - cab_plano))} & {coma(alabeo)} \\\\")
    (SALIDA / "tab_gravedad.tex").write_text("\n".join(filas) + "\n", encoding="utf-8")
    print("listo:", ", ".join(p.name for p in sorted(SALIDA.glob("tab_*.tex"))))


if __name__ == "__main__":
    main()
