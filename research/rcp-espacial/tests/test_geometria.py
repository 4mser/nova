"""Escena sintetica por trazado de rayos: piso, paredes, una cama con una persona acostada y una silla.

Camara a 1,4 m, inclinada 32 grados hacia abajo. Se conoce la verdad, asi que se puede comprobar
la altura de la camara, la postura del paciente, la superficie donde esta y que la zona de RCP caiga en piso libre.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import estado_mundo as em  # noqa: E402

W, H, F = 480, 360, 380.0
ALTURA, PITCH = 1.4, math.radians(32)
NOMBRES = {0: "wall", 3: "floor", 7: "bed ", 12: "person", 19: "chair", 53: "stairs"}
# cajas (x0, x1, y0, y1, z0, z1, etiqueta) en el mundo: X derecha, Y adelante, Z arriba
CAJAS = [(0.3, 1.7, 1.8, 3.8, 0.0, 0.55, 7), (0.7, 1.3, 2.2, 3.6, 0.55, 0.8, 12), (-1.2, -0.8, 1.5, 1.9, 0.0, 0.9, 19)]


def escena(con_etiquetas=True, con_normales=True):
    xc = np.array([1.0, 0, 0])
    yc = np.array([0, -math.sin(PITCH), -math.cos(PITCH)])
    zc = np.array([0, math.cos(PITCH), -math.sin(PITCH)])
    C = np.array([0, 0, ALTURA])
    v, u = np.mgrid[0:H, 0:W]
    dcam = np.stack([(u + 0.5 - W / 2) / F, (v + 0.5 - H / 2) / F, np.ones_like(u, float)], -1)
    d = dcam[..., :1] * xc + dcam[..., 1:2] * yc + dcam[..., 2:] * zc
    t = np.full((H, W), np.inf)
    lab = np.full((H, W), -1)
    nrm = np.zeros((H, W, 3))

    def plano(nw, dist, et):  # nw . p = dist
        den = d @ nw
        with np.errstate(divide="ignore", invalid="ignore"):
            tt = (dist - C @ nw) / den
        ok = (tt > 0) & (tt < t)
        t[ok], lab[ok] = tt[ok], et
        nrm[ok] = -np.sign(den[ok])[:, None] * nw

    plano(np.array([0, 0, 1.0]), 0.0, 3)      # piso
    plano(np.array([0, 1.0, 0]), 4.5, 0)      # pared del fondo
    plano(np.array([1.0, 0, 0]), -2.0, 0)     # pared izquierda
    plano(np.array([1.0, 0, 0]), 3.0, 0)      # pared derecha
    for x0, x1, y0, y1, z0, z1, et in CAJAS:
        lo, hi = np.array([x0, y0, z0]), np.array([x1, y1, z1])
        with np.errstate(divide="ignore", invalid="ignore"):
            a, b = (lo - C) / d, (hi - C) / d
        tn, tf = np.minimum(a, b).max(-1), np.maximum(a, b).min(-1)
        ok = (tn <= tf) & (tn > 0) & (tn < t)
        eje = np.minimum(a, b).argmax(-1)
        t[ok], lab[ok] = tn[ok], et
        n = np.zeros((H, W, 3))
        n[np.arange(H)[:, None], np.arange(W)[None, :], eje] = 1.0
        n *= -np.sign(np.take_along_axis(d, eje[..., None], -1))
        nrm[ok] = n[ok]
    p = C + t[..., None] * d
    rel = p - C
    P = np.stack([rel @ xc, rel @ yc, rel @ zc], -1)
    N = np.stack([nrm @ xc, nrm @ yc, nrm @ zc], -1)
    valido = np.isfinite(t)
    return dict(rgb=np.full((H, W, 3), 128, np.uint8), puntos=P.astype(np.float32),
                normales=(N if con_normales else np.zeros_like(N)).astype(np.float16), valido=valido,
                intrinsecos=np.array([[F / W, 0, 0.5], [0, F / H, 0.5], [0, 0, 1]], np.float32),
                etiquetas=(lab if con_etiquetas else np.full_like(lab, -1)).astype(np.int16),
                nombres_clases=json.dumps(NOMBRES if con_etiquetas else {}))


def dentro_cama(x, y):
    return 0.3 <= x <= 1.7 and 1.8 <= y <= 3.8


def test_escena_con_etiquetas():
    m = escena()
    e, ex = em.construir_estado(m, {"nombre": "sintetica"})
    assert abs(e["marco"]["altura_camara_m"] - ALTURA) < 0.03
    assert e["marco"]["metodo_piso"] == "etiquetas de piso"
    assert em.error_proyeccion(m) < 0.5
    p = e["paciente"]
    assert p is not None and p["postura"] == "acostado"
    assert p["sobre"]["nombre"] == "cama" and p["sobre"]["firme"] is False
    zs = e["candidatos_rcp"]
    assert zs, "deberia haber al menos una zona libre en el piso"
    for z in zs:
        for x, y in z["esquinas"]:
            assert not dentro_cama(x, y), f"la zona {z['id']} pisa la cama"
            assert x > -2.0, "la zona atraviesa la pared"
    assert zs[0]["distancia_referencia_m"] < 3.0
    assert any("bajalo al piso" in t for t in e["instrucciones"])
    json.dumps(e)  # serializable


def test_escena_sin_etiquetas_encuentra_piso():
    m = escena(con_etiquetas=False)
    e, _ = em.construir_estado(m, {})
    assert abs(e["marco"]["altura_camara_m"] - ALTURA) < 0.05
    assert e["marco"]["metodo_piso"] == "geometria"
    assert e["paciente"] is None


def test_desconocido_no_es_libre():
    m = escena()
    e, ex = em.construir_estado(m, {})
    g, libre = ex["grilla"], ex["libre"]
    ix, iy, ok = g.indices(np.array([[0.0, 0.2]]))  # bajo los pies de la camara: no se ve
    assert ok[0] and not libre[iy[0], ix[0]]


def test_procesar_escribe_archivos(tmp_path):
    np.savez_compressed(tmp_path / "mapas.npz", **escena())
    html = em.procesar(tmp_path)
    for f in ("estado_del_mundo.json", "foto_anotada.png", "mapa.png", "resultado.html"):
        assert (tmp_path / f).exists(), f
    assert Path(html).name == "resultado.html"
