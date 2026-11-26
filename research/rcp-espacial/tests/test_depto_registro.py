"""Fase 2 del modo departamento (PC): marco común del piso y prueba de la ronda contra el giroscopio."""
import math

import numpy as np
import pytest

from depto import registro as rg

ALTURA = 1.45


def rot_y(grados):
    """Giro alrededor del eje y de OpenCV (abajo): con y abajo, un ángulo positivo gira la vista a la derecha."""
    a = math.radians(grados)
    return np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])


def rot_x(grados):
    a = math.radians(grados)
    return np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])


def mundo_desde_comun():
    """Un mundo cualquiera (girado y corrido) para que las pruebas no dependan de que el modelo deje el piso en z."""
    A = rot_x(37) @ rot_y(-81)
    return A, np.array([2.0, -1.0, 0.5])


def ronda(rumbos, radio=0.30, cabeceo=25.0, ruido_giro=None):
    """Cámaras girando el cuerpo en el lugar, como mapa_vivo, en un mundo arbitrario.

    Marco común: x derecha, y adelante, z arriba. Cámara OpenCV: x derecha, y abajo, z adelante."""
    A, b = mundo_desde_comun()
    # cámara mirando a +y del común, inclinada `cabeceo` hacia abajo
    # columnas: ejes de la cámara (x derecha, y abajo, z adelante) en el común, sin inclinar
    base = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    poses, pisos = [], []
    r0 = rumbos[0]
    for k, r in enumerate(rumbos):
        rel = r - r0 + (ruido_giro[k] if ruido_giro is not None else 0.0)
        a = math.radians(rel)
        giro = np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])
        Rc = giro @ base @ rot_x(-cabeceo)          # cámara -> común
        c = np.append(rg.pivote(r - r0, radio), ALTURA)
        T = np.eye(4)
        T[:3, :3] = A @ Rc
        T[:3, 3] = A @ c + b
        poses.append(T)
        n_cam = Rc.T @ np.array([0, 0, 1.0])         # normal del piso en la cámara (hacia arriba)
        pisos.append((n_cam, ALTURA))
    return np.array(poses), pisos


def test_marco_comun_recupera_piso_altura_y_rumbos():
    rumbos = [50.0 + 30 * k for k in range(11)]
    poses, pisos = ronda(rumbos)
    marco = rg.marco_comun(poses, pisos)
    cams = rg.camaras_en_comun(poses, marco)
    assert all(abs(c["altura"] - ALTURA) < 1e-6 for c in cams)
    assert abs(cams[0]["x"]) < 1e-6 and abs(cams[0]["y"]) < 1e-6 and abs(cams[0]["rumbo"]) < 1e-6
    for k, c in enumerate(cams):
        assert abs(rg.envolver(c["rumbo"] - 30 * k)) < 1e-6      # positivo a la derecha, como el celular
    assert max(marco["angulos_piso"]) < 1e-6


def test_ronda_perfecta_pasa():
    rumbos = [50.0 + 30 * k for k in range(11)]
    poses, pisos = ronda(rumbos)
    marco = rg.marco_comun(poses, pisos)
    res = rg.evaluar_ronda(rg.camaras_en_comun(poses, marco), rumbos, [ALTURA] * 11)
    assert res["pasa"] and res["giro_max_error"] < 1e-6 and abs(res["cierre"]["error"]) < 1e-6
    assert res["centros_vs_pivote_mediana_m"] < 1e-6 and res["traslacion"] == "calza con el pivote"


def test_un_giro_malo_reprueba():
    rumbos = [50.0 + 30 * k for k in range(11)]
    ruido = [0.0] * 11
    ruido[5] = 8.0                                      # la foto 6 giró 8° de más según el modelo
    poses, pisos = ronda(rumbos, ruido_giro=ruido)
    marco = rg.marco_comun(poses, pisos)
    res = rg.evaluar_ronda(rg.camaras_en_comun(poses, marco), rumbos, [ALTURA] * 11)
    assert not res["pasa"] and not res["criterios"]["giro_vecinos"]
    assert res["giro_max_error"] == pytest.approx(8.0, abs=1e-6)


def test_altura_distinta_a_moge_reprueba():
    rumbos = [50.0 + 30 * k for k in range(11)]
    poses, pisos = ronda(rumbos)
    marco = rg.marco_comun(poses, pisos)
    res = rg.evaluar_ronda(rg.camaras_en_comun(poses, marco), rumbos, [ALTURA + 0.10] * 11)
    assert not res["criterios"]["altura_vs_moge"]


def test_otro_radio_deja_la_traslacion_inconclusa_sin_reprobar():
    rumbos = [50.0 + 30 * k for k in range(11)]
    poses, pisos = ronda(rumbos, radio=0.15)
    marco = rg.marco_comun(poses, pisos)
    res = rg.evaluar_ronda(rg.camaras_en_comun(poses, marco), rumbos, [ALTURA] * 11)
    assert res["traslacion"] == "inconclusa" and res["pasa"]


def test_foto_a_comun_lleva_el_piso_de_cada_foto_al_mismo_lugar():
    """Un punto del piso visto por dos fotos cae en el mismo xy del común."""
    import estado_mundo as em
    rumbos = [0.0, 30.0]
    poses, pisos = ronda(rumbos)
    marco = rg.marco_comun(poses, pisos)
    A, b = mundo_desde_comun()
    X = np.array([0.4, 1.5, 0.0])                       # un punto del piso en el común
    Xw = A @ X + b
    for T, (n, d) in zip(poses, pisos):
        R, O = em.marco_piso(np.asarray(n), d)
        P = np.linalg.inv(T) @ np.append(Xw, 1.0)        # el punto en la cámara
        Q = em.a_piso(P[:3][None], R, O)                 # y en el marco del piso de esa foto
        assert abs(Q[0, 2]) < 1e-9
        assert np.allclose(rg.foto_a_comun(Q, R, O, T, marco)[0], X, atol=1e-9)


def test_comparar_grillas_iguales_y_corridas():
    """Piso de 2×1 m con un muro interior en x = 1: corrida 10 cm, los bordes quedan a 10 cm."""
    xs, ys = np.meshgrid(np.arange(0, 2, 0.05) + 0.025, np.arange(0, 1, 0.05) + 0.025)
    todo = np.stack([xs.ravel(), ys.ravel()], 1)
    muro = np.abs(todo[:, 0] - 1.025) < 1e-9
    libre, ocup = todo[~muro], todo[muro]
    igual = rg.comparar_grillas(libre, ocup, libre, ocup)
    assert igual["acuerdo"] == 1.0 and igual["borde_p90_m"] == 0.0
    corrida = rg.comparar_grillas(libre, ocup, libre + [0.10, 0], ocup + [0.10, 0])
    assert corrida["acuerdo"] < 1.0 and corrida["borde_mediana_m"] == pytest.approx(0.10, abs=1e-6)


def test_sin_piso_fiable_no_hay_marco():
    poses, _ = ronda([0.0, 30.0])
    with pytest.raises(ValueError):
        rg.marco_comun(poses, [None, None])


def test_generar_kernel_reemplaza_constantes_y_pide_gpu(tmp_path):
    import ast
    import json as js
    from depto import registrar
    d = registrar.generar_kernel("depto_x", ["completo"], tmp_path / "k")
    codigo = (d / "depto_registro.py").read_text(encoding="utf-8")
    ast.parse(codigo)
    assert "NOMBRE = 'depto_x'" in codigo and "MODOS = ['completo']" in codigo
    meta = js.loads((d / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["enable_gpu"] and meta["is_private"] and meta["dataset_sources"] == [registrar.DATASET]


def test_resumen_muestra_los_errores_del_kernel_y_la_falta_de_modos():
    from depto import registrar
    inf = {"fotos": ["a", "b"], "pase": rg.PASE_RONDA, "modos": {},
           "kernel": {"errores": ["completo: TypeError('cuda')"]}}
    texto = registrar.resumen(inf)
    assert "ERRORES DEL KERNEL" in texto and "completo: TypeError" in texto
    assert "NINGÚN MODO DEVOLVIÓ POSES" in texto


def test_elegir_prefiere_calibrado_si_pasa_y_si_no_el_primero_que_pase():
    from depto import registrar
    ok, malo = {"prueba_ronda": {"pasa": True}}, {"prueba_ronda": {"pasa": False}}
    assert registrar.elegir({"modos": {"completo": ok, "calibrado": ok}}) == "calibrado"
    assert registrar.elegir({"modos": {"completo": ok, "calibrado": malo}}) == "completo"
    assert registrar.elegir({"modos": {"completo": malo, "calibrado": {"prueba_ronda": None}}}) is None
