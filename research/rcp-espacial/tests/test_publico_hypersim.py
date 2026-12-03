"""Adaptador de Hypersim al formato del núcleo (mapas.npz, poses): ejes, rayos, normales y clases."""
import json
import math

import numpy as np

import estado_mundo as em
from publico import hypersim as hs

W, H = 64, 48


def test_intrinsecos_de_60_grados():
    K = hs.intrinsecos_px(W, H, fov_x=math.radians(60))
    assert math.isclose(K[0, 0], (W / 2) / math.tan(math.radians(30)), rel_tol=1e-9)
    assert math.isclose(K[0, 0], K[1, 1], rel_tol=1e-9)           # píxeles cuadrados
    assert (K[0, 2], K[1, 2]) == (W / 2, H / 2)


def test_rayos_respetan_la_distancia_euclidiana():
    K = hs.intrinsecos_px(W, H, fov_x=math.radians(60))
    dist = np.full((H, W), 3.0)
    P = hs.puntos_camara(dist, K)
    assert np.allclose(np.linalg.norm(P, axis=-1), 3.0)
    assert P[0, 0, 0] < 0 and P[0, 0, 1] < 0                       # arriba a la izquierda: x<0, y<0 (OpenCV)
    assert np.all(P[..., 2] > 0)


def test_pose_opengl_a_opencv():
    # cámara en (1, 2, 1.5) mirando hacia +y del mundo, con +z del mundo arriba (convención de Hypersim)
    # columnas: x_cam (derecha), y_cam (arriba), z_cam (hacia atrás) en el mundo
    R_gl = np.column_stack([[1, 0, 0], [0, 0, 1], [0, -1, 0]]).astype(float)
    t = np.array([1.0, 2.0, 1.5])
    T = hs.pose_opencv(R_gl, t)
    adelante = T[:3, :3] @ np.array([0, 0, 1.0])
    abajo = T[:3, :3] @ np.array([0, 1.0, 0])
    assert np.allclose(adelante, [0, 1, 0])
    assert np.allclose(abajo, [0, 0, -1])
    assert np.allclose(T[:3, :3] @ np.array([0, 0, 2.0]) + T[:3, 3], [1, 4, 1.5])


def test_normales_miran_a_la_camara():
    K = hs.intrinsecos_px(W, H, fov_x=math.radians(60))
    u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    z = 2.0
    P = np.stack([(u - K[0, 2]) / K[0, 0] * z, (v - K[1, 2]) / K[1, 1] * z, np.full_like(u, z)], -1)
    N = hs.normales(P)
    centro = N[5:-5, 5:-5].reshape(-1, 3)
    assert np.allclose(centro, [0, 0, -1], atol=1e-6)


def test_clases_caen_en_las_categorias_del_nucleo():
    cat = {nyu: em.categoria(nombre) for nyu, nombre in hs.NOMBRE_ADE.items()}
    assert cat[2] == "suelo"          # floor
    assert cat[20] == "suelo"         # floor mat -> rug
    assert cat[4] == "blando"         # bed
    assert cat[6] == "blando"         # sofa
    assert cat[7] == "elevado"        # table
    assert cat[14] == "elevado"       # desk
    assert cat[8] == "estructura"     # door
    assert cat[9] == "estructura"     # window
    assert cat[1] == "estructura"     # wall
    assert cat[31] == "persona"


def test_mapas_con_el_formato_del_nucleo():
    K = hs.intrinsecos_px(W, H, fov_x=math.radians(60))
    dist = np.full((H, W), 2.5, np.float32)
    dist[0, 0] = np.nan
    sem = np.full((H, W), 2, np.int16)
    sem[:10] = -1
    rgb = np.zeros((H, W, 3), np.uint8)
    m = hs.a_mapas(rgb, dist, sem, K)
    assert set(m) >= {"rgb", "puntos", "normales", "valido", "intrinsecos", "etiquetas", "nombres_clases",
                      "mascara_personas"}
    assert m["puntos"].shape == (H, W, 3) and m["puntos"].dtype == np.float32
    assert not m["valido"][0, 0] and m["valido"][20, 20]
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    assert nombres[2] == "floor"
    assert m["etiquetas"][0, 5] == -1
    fx_norm = float(m["intrinsecos"][0, 0])
    assert math.isclose(math.degrees(2 * math.atan(0.5 / fx_norm)), 60.0, rel_tol=1e-6)
    assert em.error_proyeccion(m) < 0.01


def test_rayos_de_hypersim_se_descomponen_en_k_y_un_giro():
    # una matriz de rayos con el plano de la imagen inclinado (como ai_050_003) = K triangular + rotación
    W_, H_ = 1024, 768
    M = np.array([[0.5778, 0.0, 0.0], [0.0, 0.4359, 0.0], [0.0636, 0.0044, -1.0048]])
    A = hs.matriz_rayos(M, W_, H_)
    K, R = hs.descomponer_rayos(A)
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-9) and np.linalg.det(R) > 0
    assert K[2, 2] == 1.0 and abs(K[1, 0]) < 1e-9 and abs(K[2, 0]) < 1e-9 and abs(K[2, 1]) < 1e-9
    px = np.array([[0.5, 0.5, 1.0], [512.0, 384.0, 1.0], [1023.5, 767.5, 1.0]]).T
    r1 = A @ px
    r2 = R @ np.linalg.solve(K, px)
    r1 /= np.linalg.norm(r1, axis=0)
    r2 /= np.linalg.norm(r2, axis=0)
    assert np.allclose(r1, r2, atol=1e-9)
    assert np.all(r1[2] > 0)                                   # hacia adelante en OpenCV
