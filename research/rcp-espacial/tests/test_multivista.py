"""Tests de la fase 0 (unir fotos): metricas de registro sobre una pieza-caja sintetica.

Todo en CPU con numpy; ninguna red neuronal.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kaggle_modelos  # noqa: E402
import kaggle_multivista  # noqa: E402
import multivista as mv  # noqa: E402

H, W, F = 120, 160, 110.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1.0]])
CAJA = (np.array([0.0, 0.0, 0.0]), np.array([4.0, 3.0, 2.5]))   # pieza de 4 x 3 m y 2,5 m de alto, z hacia arriba
ALTURA = 1.2


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def pose(x, y, guinada_grados, altura=ALTURA):
    """Camara OpenCV (x derecha, y abajo, z adelante) horizontal, mirando hacia +y del mundo girada en z.
    Devuelve camara->mundo (4, 4)."""
    base = np.column_stack([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]])   # columnas: ejes de la camara en el mundo
    T = np.eye(4)
    T[:3, :3] = rot_z(math.radians(guinada_grados)) @ base
    T[:3, 3] = [x, y, altura]
    return T


def renderizar(T):
    """Puntos (H, W, 3) en el marco de la camara y normales hacia adentro de la caja, en el marco de la camara."""
    lo, hi = CAJA
    col, fila = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    rayo = np.stack([(col - K[0, 2]) / F, (fila - K[1, 2]) / F, np.ones_like(col)], -1)   # z = 1
    R, C = T[:3, :3], T[:3, 3]
    d = rayo @ R.T
    with np.errstate(divide="ignore", invalid="ignore"):
        t_hi = np.where(d > 0, (hi - C) / d, np.inf)
        t_lo = np.where(d < 0, (lo - C) / d, np.inf)
    t_eje = np.minimum(t_hi, t_lo)
    eje = np.argmin(t_eje, -1)
    t = np.min(t_eje, -1)
    P = rayo * t[..., None]
    n_mundo = np.zeros(d.shape)
    signo = np.where(np.take_along_axis(d, eje[..., None], -1)[..., 0] > 0, -1.0, 1.0)
    np.put_along_axis(n_mundo, eje[..., None], signo[..., None], -1)
    N = n_mundo @ R          # (R^T n) por fila
    return P, N


def vista(T, escala=1.0):
    P, N = renderizar(T)
    return {"rgb": np.zeros((H, W, 3), np.uint8), "puntos": (P * escala).astype(np.float32),
            "normales": N.astype(np.float16), "valido": np.ones((H, W), bool),
            "intrinsecos": np.array([[F / W, 0, 0.5], [0, F / H, 0.5], [0, 0, 1]], np.float32),
            "etiquetas": np.full((H, W), -1, np.int16), "nombres_clases": json.dumps({})}


def test_intrinsecos_normalizados_a_pixeles():
    Kn = np.array([[0.7, 0, 0.5], [0, 0.4, 0.5], [0, 0, 1]])
    Kp = mv.intrinsecos_px(Kn, ancho=576, alto=1024)
    assert np.allclose(Kp, [[0.7 * 576, 0, 288], [0, 0.4 * 1024, 512], [0, 0, 1]])


def test_render_sintetico_es_coherente():
    """La caja vista por la camara: el piso queda a ALTURA bajo la camara y su normal apunta hacia arriba (y < 0)."""
    P, N = renderizar(pose(2.0, 0.5, 0))
    fila_baja = P[-1, W // 2]
    assert fila_baja[1] == pytest.approx(ALTURA, abs=1e-6)          # y de la camara apunta abajo
    assert N[-1, W // 2] == pytest.approx([0, -1, 0], abs=1e-6)


def test_residuo_cero_con_poses_verdaderas():
    Ti, Tj = pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)
    Pi, Pj = renderizar(Ti)[0], renderizar(Tj)[0]
    v = np.ones((H, W), bool)
    r = mv.residuo(Pi, v, Ti, Pj, v, Tj, K)
    assert r["solape"] > 0.4
    assert r["mediana_abs"] < 0.01
    assert r["frac_5cm"] > 0.9


def test_residuo_crece_con_error_de_pose_hacia_adelante():
    Ti, Tj = pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)
    Pi, Pj = renderizar(Ti)[0], renderizar(Tj)[0]
    v = np.ones((H, W), bool)
    malo = Tj.copy()
    malo[:3, 3] += [0.0, 0.2, 0.0]
    r = mv.residuo(Pi, v, Ti, Pj, v, malo, K)
    assert r["mediana_abs"] > 0.05


def correspondencias_exactas(Ti, Tj, paso=6):
    """Pixeles de la vista i y donde caen en la vista j con las poses verdaderas (coordenadas de OpenCV:
    centro del pixel en enteros)."""
    Pi = renderizar(Ti)[0]
    fila, col = np.mgrid[0:H:paso, 0:W:paso]
    X = Pi[fila, col].reshape(-1, 3)
    Xw = X @ Ti[:3, :3].T + Ti[:3, 3]
    Xj = (Xw - Tj[:3, 3]) @ Tj[:3, :3]
    u = F * Xj[:, 0] / Xj[:, 2] + K[0, 2] - 0.5
    w = F * Xj[:, 1] / Xj[:, 2] + K[1, 2] - 0.5
    dentro = (Xj[:, 2] > 0) & (u > 0) & (u < W - 1) & (w > 0) & (w < H - 1)
    uv_i = np.stack([col.ravel(), fila.ravel()], -1).astype(float)[dentro]
    return uv_i, np.stack([u, w], -1)[dentro]


def test_deslizamiento_paralelo_lo_ven_las_correspondencias_y_no_la_profundidad():
    """Un error de pose paralelo a las paredes y al piso deja la profundidad igual (el residuo no lo ve),
    pero el mismo punto de las dos fotos cae en otro lugar del mundo."""
    Ti, Tj = pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)
    Pi, Pj = renderizar(Ti)[0], renderizar(Tj)[0]
    v = np.ones((H, W), bool)
    malo = Tj.copy()
    malo[:3, 3] += [0.15, 0.0, 0.0]
    assert mv.residuo(Pi, v, Ti, Pj, v, malo, K)["mediana_abs"] < 0.02
    uv_i, uv_j = correspondencias_exactas(Ti, Tj)
    bien = mv.distancia_correspondencias(Pi, v, Ti, Pj, v, Tj, K, uv_i, uv_j)
    mal = mv.distancia_correspondencias(Pi, v, Ti, Pj, v, malo, K, uv_i, uv_j)
    assert bien["n"] > 50
    assert bien["mediana_m"] < 0.02 and bien["mediana_px"] < 0.5
    assert mal["mediana_m"] == pytest.approx(0.15, abs=0.03)
    assert mal["mediana_px"] > 3


def test_sift_encuentra_un_desplazamiento_conocido():
    rng = np.random.default_rng(0)
    import cv2
    base = cv2.GaussianBlur((rng.random((260, 260)) * 255).astype(np.uint8), (0, 0), 1.5)
    a = np.repeat(base[20:220, 20:220, None], 3, -1)
    b = np.repeat(base[23:223, 13:213, None], 3, -1)      # b(f, c) = a(f + 3, c - 7)
    uv_a, uv_b = mv.correspondencias(a, b)
    assert len(uv_a) > 30
    assert np.median(uv_a - uv_b, 0) == pytest.approx([-7, 3], abs=0.3)


def test_sin_solape_si_miran_a_lados_opuestos():
    Ti, Tj = pose(2.0, 1.5, 0), pose(2.0, 1.5, 180)
    Pi, Pj = renderizar(Ti)[0], renderizar(Tj)[0]
    v = np.ones((H, W), bool)
    r = mv.residuo(Pi, v, Ti, Pj, v, Tj, K)
    assert r["solape"] < 0.02


def test_correccion_de_escala_por_vista():
    """Si una vista viene 20 % grande, el residuo sube; con su escala corregida vuelve a ~0."""
    Ti, Tj = pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)
    Pi, Pj = renderizar(Ti)[0] * 1.2, renderizar(Tj)[0]
    v = np.ones((H, W), bool)
    assert mv.residuo(Pi, v, Ti, Pj, v, Tj, K)["mediana_abs"] > 0.1
    assert mv.residuo(Pi, v, Ti, Pj, v, Tj, K, escala_i=1 / 1.2)["mediana_abs"] < 0.01


def test_plano_a_mundo_ida_y_vuelta():
    T = pose(1.0, 2.0, 40)
    n_w, d_w = np.array([0, 0, 1.0]), 0.0               # piso z = 0
    R, t = T[:3, :3], T[:3, 3]
    n_c = R.T @ n_w
    d_c = d_w + n_w @ t                                  # n_w.(R p + t) + d_w = 0  ->  (R^T n_w).p + (n_w.t + d_w) = 0
    n2, d2 = mv.plano_a_mundo(n_c, d_c, T)
    assert n2 == pytest.approx(n_w, abs=1e-9)
    assert d2 == pytest.approx(d_w, abs=1e-9)


def test_piso_de_vista_sin_etiquetas_usa_normales():
    p = mv.piso_de_vista(vista(pose(2.0, 0.5, 10)))
    assert p is not None
    assert p["altura"] == pytest.approx(ALTURA, abs=0.02)


def registro_falso(nombre, poses, vistas, escala_ma=1.0):
    """Lo que devolveria MapAnything si acertara: las mismas poses y la profundidad de entrada (por escala_ma)."""
    z = np.stack([v["puntos"][..., 2] for v in vistas]).astype(np.float32)
    intr = np.stack([mv.intrinsecos_px(v["intrinsecos"], W, H) for v in vistas]).astype(np.float32)
    return {f"{nombre}_poses": np.stack(poses), f"{nombre}_intr": intr, f"{nombre}_intr_in": intr,
            f"{nombre}_depth": z * escala_ma, f"{nombre}_depth_in": z,
            f"{nombre}_pts_cam": (np.stack([v["puntos"] for v in vistas]) * escala_ma).astype(np.float16),
            f"{nombre}_mask": np.ones(z.shape, bool), f"{nombre}_escala": np.ones(len(vistas))}


def test_evaluar_grupo_que_pasa():
    poses = [pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)]
    vistas = [vista(T) for T in poses]
    reg = registro_falso("g", poses, vistas)
    res = mv.evaluar_datos(vistas, reg, [("g", [0, 1], "completo", None)], {"g": {"segundos": 1.0}})
    g = res["grupos"]["g"]
    assert g["pasa"] is True, g["motivos"]
    assert g["escalas"] == pytest.approx([1.0, 1.0], abs=1e-3)
    assert all(p["angulo"] < 0.5 and abs(p["dif_altura"]) < 0.02 for p in g["pisos"])
    assert res["pasa_fase0"] is True


def test_evaluar_grupo_que_falla_por_pose():
    poses = [pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)]
    vistas = [vista(T) for T in poses]
    malas = [poses[0], poses[1].copy()]
    malas[1][:3, 3] += [0.0, 0.2, 0.0]
    reg = registro_falso("g", malas, vistas)
    res = mv.evaluar_datos(vistas, reg, [("g", [0, 1], "completo", None)], {"g": {"segundos": 1.0}})
    assert res["grupos"]["g"]["pasa"] is False
    assert res["pasa_fase0"] is False


def test_foto_nueva_se_alinea_a_las_poses_fijas():
    """Paso incremental: las fotos anteriores entran con pose fija; si MapAnything devuelve todo en otro marco
    (aqui, corrido y girado), la foto nueva se lleva al marco de las fijas y la deriva de las fijas sale ~0."""
    fijas = [pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)]
    nueva = pose(2.6, 0.8, 50)
    G = np.eye(4)
    G[:3, :3] = rot_z(0.3)
    G[:3, 3] = [0.5, -0.2, 0.1]
    salida = np.stack([G @ T for T in fijas + [nueva]])
    entrada = np.stack(fijas + [np.full((4, 4), np.nan)])
    poses, deriva = mv.alinear_incremental(entrada, salida)
    assert np.allclose(poses[-1], nueva, atol=1e-9)
    assert np.allclose(poses[:2], fijas, atol=1e-9)
    assert deriva["traslacion_m"] < 1e-9 and deriva["rotacion_grados"] < 1e-6


def test_evaluar_grupo_incremental():
    fijas = [pose(2.0, 0.5, 0), pose(2.4, 0.6, 25)]
    nueva = pose(2.6, 0.8, 50)
    vistas = [vista(T) for T in fijas + [nueva]]
    reg = registro_falso("inc", fijas + [nueva], vistas)
    reg["inc_poses_in"] = np.stack(fijas + [np.full((4, 4), np.nan)])
    res = mv.evaluar_datos(vistas, reg, [("inc", [0, 1, 2], "incremental", "previo")], {"inc": {"segundos": 1.0}})
    g = res["grupos"]["inc"]
    assert g["pasa"] is True, g["motivos"]
    assert {p["de"] for p in g["pares"]} | {p["a"] for p in g["pares"]} == {0, 1, 2}
    assert g["deriva_fijas"]["traslacion_m"] < 1e-6


def test_constantes_iguales_al_nucleo_de_la_foto():
    for c in ("MOGE_REPO", "MOGE_COMMIT", "UTILS3D", "MOGE_PESOS", "SEGMENTADORES"):
        assert getattr(kaggle_multivista, c) == getattr(kaggle_modelos, c), c


def test_generar_kernel_reemplaza_constantes(tmp_path):
    grupos = [("a", [0, 1], "completo", None), ("b", [0, 1, 2], "incremental", "a")]
    d = mv.generar_kernel([b"\xff\xd8uno", b"\xff\xd8dos", b"\xff\xd8tres"], [58.9, None, None], "prueba", grupos,
                          destino=tmp_path)
    codigo = (d / "kaggle_multivista.py").read_text(encoding="utf-8")
    compile(codigo, "kernel", "exec")
    ns = {}
    for linea in codigo.splitlines():
        if linea.startswith(("CUADROS_B64 = ", "FOV_X = ", "NOMBRE = ", "GRUPOS = ")):
            exec(linea, ns)
    assert len(ns["CUADROS_B64"]) == 3 and ns["FOV_X"] == [58.9, None, None] and ns["NOMBRE"] == "prueba"
    assert [tuple(g) for g in ns["GRUPOS"]] == grupos
    meta = json.loads((d / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["is_private"] is True and meta["enable_gpu"] is False
    assert meta["id"].endswith("/" + mv.SLUG) and meta["dataset_sources"] == []


def test_generar_kernel_con_dataset_no_embebe_fotos(tmp_path):
    d = mv.generar_kernel([b"\xff\xd8uno"] * 7, None, "prueba", [], destino=tmp_path, dataset=mv.DATASET)
    codigo = (d / "kaggle_multivista.py").read_text(encoding="utf-8")
    assert "CUADROS_B64 = None" in codigo
    assert len(codigo) < 40_000
    meta = json.loads((d / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["dataset_sources"] == [mv.DATASET]
