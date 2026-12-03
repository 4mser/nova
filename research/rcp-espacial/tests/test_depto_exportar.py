"""Fase 4 (parte 1): la maqueta 3D en el marco común y el PLY."""
import numpy as np

from depto import exportar


def test_piso3d_a_comun_coincide_con_la_version_2d():
    from depto import unir
    rng = np.random.default_rng(1)
    R = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    O = rng.normal(size=3)
    M = np.eye(4)
    M[:3, :3] = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    M[:3, 3] = rng.normal(size=3)
    xy = rng.normal(size=(5, 2))
    Q = np.column_stack([xy, np.zeros(5)])
    assert np.allclose(exportar.piso3d_a_comun(Q, R, O, M)[:, :2], unir.piso_a_comun(xy, R, O, M))


def test_ply_binario_se_puede_leer(tmp_path):
    xyz = np.array([[0, 0, 0], [1, 2, 3]], np.float32)
    rgb = np.array([[255, 0, 0], [0, 255, 0]], np.uint8)
    ruta = tmp_path / "n.ply"
    exportar.escribir_ply(ruta, xyz, rgb)
    datos = ruta.read_bytes()
    fin = datos.index(b"end_header\n") + len(b"end_header\n")
    assert b"element vertex 2" in datos[:fin]
    reg = np.frombuffer(datos[fin:], dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                            ("r", "u1"), ("g", "u1"), ("b", "u1")])
    assert reg["z"][1] == 3 and reg["g"][1] == 255
