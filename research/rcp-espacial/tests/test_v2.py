"""Tests de la version 2: consistencia entre vistas, cuadros clave por movimiento y voto de etiquetas.

Todo en CPU con datos sinteticos (operaciones de tensores chicas, ninguna red neuronal).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import escanear  # noqa: E402
import nube_estado  # noqa: E402
import reconstruccion_v2 as r2  # noqa: E402

H, W, F = 60, 80, 70.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]], float)


def camara_mirando_abajo(cx, cy, altura=2.0):
    """Camara en (cx, cy, altura) mirando hacia -z (al piso z=0). Devuelve extrinseco camara-desde-mundo (3, 4)."""
    R = np.array([[1.0, 0, 0], [0, -1, 0], [0, 0, -1]])   # x cam = x mundo, y cam = -y, z cam = -z
    C = np.array([cx, cy, altura])
    return np.hstack([R, (-R @ C)[:, None]])


def profundidad_piso(E):
    """Profundidad del plano z=0 vista desde la camara E (camara mirando abajo: z constante = altura)."""
    altura = -(E[:, :3].T @ E[:, 3])[2]
    return np.full((H, W), altura, float)


def escena_tres_camaras():
    E = np.stack([camara_mirando_abajo(x, 0.0) for x in (-0.2, 0.0, 0.2)])
    prof = np.stack([profundidad_piso(e) for e in E])
    intr = np.stack([K] * 3)
    return prof, E, intr


def test_piso_consistente_en_todas_las_vistas():
    pytest.importorskip("torch")
    prof, E, intr = escena_tres_camaras()
    vec = r2.vecinos_camaras(E)
    cons, vis = r2.consistencia(prof, E, intr, vec)
    centro = (slice(20, 40), slice(30, 50))
    assert (cons[1][centro] == 2).all()            # la camara del medio ve el piso igual que sus dos vecinas
    assert (vis[1][centro] == 2).all()


def test_objeto_que_se_mueve_queda_inconsistente():
    pytest.importorskip("torch")
    prof, E, intr = escena_tres_camaras()
    prof[1, 20:40, 30:50] = 1.2                      # algo a 0,8 m del piso solo en el cuadro del medio
    vec = r2.vecinos_camaras(E)
    cons, vis = r2.consistencia(prof, E, intr, vec)
    assert (cons[1][25:35, 35:45] == 0).all()
    conf = np.ones_like(prof) + np.random.default_rng(0).random(prof.shape)
    sel = r2.mascara_puntos(conf, cons, vis, conf_pct=0)
    assert not sel[1][25:35, 35:45].any()            # el fantasma no entra a la nube
    assert sel[0][20:40, 20:40].mean() > 0.5         # el piso de las otras vistas si


def test_vecinos_excluyen_camaras_que_miran_al_reves():
    E = np.stack([camara_mirando_abajo(0, 0), camara_mirando_abajo(0.1, 0)])
    E_al_reves = E[1].copy()
    E_al_reves[:, :3] = E_al_reves[:, :3] @ np.diag([1, -1, -1])   # gira 180 grados en x: mira hacia arriba
    vec = r2.vecinos_camaras(np.stack([E[0], E[1], E_al_reves]))
    assert vec[0] == [1]


def textura(h=180, w=320, semilla=0):
    import cv2
    rng = np.random.default_rng(semilla)
    img = (rng.random((h // 4, w // 4)) * 255).astype(np.uint8)
    return cv2.resize(img, (w * 2, h), interpolation=cv2.INTER_CUBIC)


def test_quedarse_quieto_no_agrega_cuadros_clave():
    base = textura()
    quieto = [base[:, :320].copy() for _ in range(60)]
    moviendo = [base[:, 4 * t:4 * t + 320].copy() for t in range(1, 70)]
    grises = quieto + moviendo
    nitidez = np.full(len(grises), 100.0)
    claves = escanear.elegir_clave(grises, nitidez, umbral=0.06)
    assert sum(1 for c in claves if c < 60) == 1      # 2 s quieto: un solo cuadro clave
    assert sum(1 for c in claves if c >= 60) >= 3     # moverse si agrega


def test_cuadro_clave_evita_el_movido():
    base = textura()
    grises = [base[:, 6 * t:6 * t + 320].copy() for t in range(40)]
    nitidez = np.full(40, 100.0)
    nitidez[::2] = 10.0                                # cuadros pares movidos
    claves = escanear.elegir_clave(grises, nitidez, umbral=0.06)
    assert all(nitidez[c] == 100.0 for c in claves[1:])


def test_voto_borra_etiquetas_sueltas():
    rng = np.random.default_rng(0)
    P = rng.random((20000, 3)) * [2.0, 2.0, 0.02]       # un piso de 2 x 2 m
    lab = np.full(len(P), 3)                             # 'floor'
    ruido = rng.random(len(P)) < 0.1
    lab[ruido] = 90                                      # 10 % de 'airplane' repartido al azar
    votado = nube_estado.votar_etiquetas(P, lab)
    assert (votado == 3).mean() > 0.98


def test_voto_mantiene_objetos_reales():
    rng = np.random.default_rng(1)
    piso = rng.random((20000, 3)) * [2.0, 2.0, 0.02]
    cama = rng.random((8000, 3)) * [0.9, 1.9, 0.05] + [0.5, 0.0, 0.5]
    P = np.vstack([piso, cama])
    lab = np.r_[np.full(len(piso), 3), np.full(len(cama), 7)]
    votado = nube_estado.votar_etiquetas(P, lab)
    assert (votado[len(piso):] == 7).mean() > 0.95


def test_recortar_cuadros(tmp_path):
    for i in range(10):
        (tmp_path / f"cuadro_{i:03d}.jpg").write_bytes(bytes([i]))
    assert escanear.recortar_cuadros(tmp_path, 4) == 4
    nombres = sorted(p.name for p in tmp_path.glob("cuadro_*.jpg"))
    assert nombres == [f"cuadro_{i:03d}.jpg" for i in range(4)]
    assert [p.read_bytes()[0] for p in sorted(tmp_path.glob("cuadro_*.jpg"))] == [0, 3, 6, 9]


@pytest.mark.parametrize("geometria", ["vggt", "da3"])
def test_generar_kernel_v2_compila(geometria, tmp_path):
    d = escanear.generar_kernel_v2("escaneo_prueba_v2", geometria, carpeta=tmp_path)
    codigo = (d / "kaggle_escaneo_v2.py").read_text(encoding="utf-8")
    compile(codigo, "kaggle_escaneo_v2.py", "exec")
    assert "NOMBRE_ESCANEO = 'escaneo_prueba_v2'" in codigo
    assert f"GEOMETRIA = {geometria!r}" in codigo
    assert json.loads((d / "kernel-metadata.json").read_text())["id"].endswith(
        "da3" if geometria == "da3" else "v2")


def test_desproyectar_inverso_de_proyectar():
    prof, E, intr = escena_tres_camaras()
    P = r2.desproyectar(prof, E, intr)
    assert np.allclose(P[..., 2], 0.0, atol=1e-6)          # todo cae en el piso z = 0
    assert np.allclose(P[1, 30, 40, :2], [0.0, 0.0], atol=0.02)   # el centro de la camara del medio
