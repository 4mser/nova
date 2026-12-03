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


def escena(con_etiquetas=True, con_normales=True, cajas=None):
    cajas = CAJAS if cajas is None else cajas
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
    for x0, x1, y0, y1, z0, z1, et in cajas:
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


# persona acostada directo en el piso despejado, a lo largo de y; la silla queda lejos
EN_PISO = [(0.2, 0.7, 2.0, 3.7, 0.0, 0.25, 12), (-1.2, -0.8, 1.5, 1.9, 0.0, 0.9, 19)]


def test_piso_bajo_el_paciente_no_es_libre_pero_sirve_para_su_zona():
    """El piso que tapa el paciente nadie lo vio: no se exporta como libre. Pero el paciente esta ahi, asi que
    su propia zona de RCP si puede usar ese lugar (hazle la RCP ahi mismo)."""
    e, ex = em.construir_estado(escena(cajas=EN_PISO), {})
    p = e["paciente"]
    assert p is not None and p["sobre"]["categoria"] == "suelo" and p["postura"] == "acostado"
    g = ex["grilla"]
    ix, iy, ok = g.indices(np.array([[0.45, 2.85]]))  # centro del cuerpo
    assert ok[0]
    assert not ex["libre"][iy[0], ix[0]], "el piso bajo el paciente salio como libre"
    assert ex["huella_paciente"][iy[0], ix[0]], "falta la huella del paciente"
    assert e["piso"]["huella_paciente_m2"] > 0.3
    zs = e["candidatos_rcp"]
    assert zs and zs[0]["distancia_referencia_m"] < 0.7
    assert any("ahi mismo" in t for t in e["instrucciones"])


def test_personas_recortadas_quedan_fuera_y_se_dice():
    """Con el kernel nuevo, lo que tapaba una persona llega inválido y con su máscara: el mundo queda sin ella,
    su piso no es libre y el texto dice que la persona se sigue aparte."""
    m = escena(cajas=EN_PISO)
    masc = np.asarray(m["etiquetas"]) == 12
    m["valido"] = m["valido"] & ~masc
    m["mascara_personas"] = masc
    e, ex = em.construir_estado(m, {})
    assert e["paciente"] is None and e["fuente"]["personas_recortadas_px"] == int(masc.sum())
    g = ex["grilla"]
    ix, iy, ok = g.indices(np.array([[0.45, 2.85]]))
    assert ok[0] and not ex["libre"][iy[0], ix[0]]
    assert any("se siguen aparte" in t for t in e["instrucciones"])


def test_personas_recortadas_con_zonas_dicen_la_zona():
    m = escena()
    masc = np.asarray(m["etiquetas"]) == 12
    m["valido"] = m["valido"] & ~masc
    m["mascara_personas"] = masc
    e, _ = em.construir_estado(m, {})
    assert e["paciente"] is None and e["candidatos_rcp"]
    assert any(t.startswith("Zona 1 para la RCP") for t in e["instrucciones"])


def test_recorte_con_gemelo_busca_la_zona_junto_al_paciente():
    """Con el recorte, los píxeles del paciente llegan inválidos y el núcleo no lo ve. Sin la posición de su
    gemelo, la zona se busca junto a la cámara. Con ella, la zona queda junto al paciente y puede usar el piso
    que él tapa (la sombra de su máscara sobre el piso), que sigue sin ser libre para los demás."""
    m = escena(cajas=EN_PISO)
    masc = np.asarray(m["etiquetas"]) == 12
    m["valido"] = m["valido"] & ~masc
    m["mascara_personas"] = masc
    sin, _ = em.construir_estado(m, {})
    assert sin["referencia"]["tipo"] == "camara"
    e, ex = em.construir_estado(m, {"paciente_xy": [0.45, 2.85]})
    assert e["referencia"] == {"tipo": "gemelo", "xy": [0.45, 2.85]}
    zs = e["candidatos_rcp"]
    assert zs and zs[0]["distancia_referencia_m"] < 0.7, zs[:1]
    g = ex["grilla"]
    ix, iy, ok = g.indices(np.array([[0.45, 2.85]]))
    assert ok[0] and ex["huella_paciente"][iy[0], ix[0]] and not ex["libre"][iy[0], ix[0]]
    assert e["piso"]["huella_paciente_m2"] > 0.3
    assert any("gemelo" in t for t in e["instrucciones"])
    assert any("ahi mismo" in t for t in e["instrucciones"])


def test_gemelo_lejos_de_la_sombra_no_inventa_huella():
    """La huella sale de la sombra de la máscara cerca del gemelo: si el gemelo está donde no hay nadie
    recortado, no hay piso tapado que usar y la zona tiene que caber en piso visto libre."""
    m = escena(cajas=EN_PISO)
    masc = np.asarray(m["etiquetas"]) == 12
    m["valido"] = m["valido"] & ~masc
    m["mascara_personas"] = masc
    e, ex = em.construir_estado(m, {"paciente_xy": [2.2, 1.5]})
    assert e["referencia"]["tipo"] == "gemelo" and ex["huella_paciente"].sum() == 0


def test_sobre_que_esta_el_paciente_no_depende_del_orden_de_los_objetos():
    """Los objetos se ordenan por tamaño después de numerarlos: el paciente sobre la cama tiene que quedar sobre
    la cama aunque un objeto chico se haya numerado antes que ella."""
    NOMBRES[5] = "table"
    try:
        cajas = CAJAS + [(-0.6, -0.2, 3.0, 3.4, 0.0, 0.75, 5)]   # mesita chica lejos del paciente, numerada antes que la cama
        e, _ = em.construir_estado(escena(cajas=cajas), {})
    finally:
        del NOMBRES[5]
    clases = [o["clase"] for o in e["superficies"] + e["objetos"]]
    assert "table" in clases, clases
    p = e["paciente"]
    assert p is not None and p["sobre"]["nombre"] == em.espanol("bed"), p["sobre"]


def test_piso_geometrico_sin_respaldo_de_etiquetas_no_es_fiable():
    """Fotos 491, 735 y 874 del 25-11: sin piso etiquetado, la vía geométrica toma un plano que las etiquetas
    dicen que es pared, libro o computador. Ese plano no es fiable: no hay zonas ni piso libre, y se dice."""
    m = escena()
    lab = np.asarray(m["etiquetas"]).copy()
    lab[lab == 3] = 0              # el piso etiquetado como pared: ningún píxel de piso
    m["etiquetas"] = lab
    e, ex = em.construir_estado(m, {})
    assert e["marco"]["metodo_piso"] == "geometria"
    assert e["marco"]["piso_fiable"] is False and e["marco"]["motivo_piso"]
    assert e["candidatos_rcp"] == [] and not ex["libre"].any()
    assert any("piso" in t and "no" in t.lower() for t in e["instrucciones"][:2]), e["instrucciones"]
    g = em.grafo_escena(e, np.array([[0.0, 0.0, e["marco"]["altura_camara_m"]]]))
    assert not any(a["rel"] == "sobre" for a in g["aristas"])


def test_piso_bueno_es_fiable():
    for m in (escena(), escena(con_etiquetas=False)):
        e, _ = em.construir_estado(m, {})
        assert e["marco"]["piso_fiable"] is True, e["marco"]


def _obj(id_, nombre, z0, z1, x=0.0, y=1.0, ancho=0.8):
    return dict(id=id_, nombre=nombre, categoria="otro", centro=[x, y, (z0 + z1) / 2], dims_m=[ancho, ancho, z1 - z0],
                altura_min_m=z0, altura_max_m=z1)


def test_grafo_sin_ciclos_ni_silla_sobre_silla():
    """Foto 835: la mesa quedó sobre la caja y la caja sobre la mesa. Foto 896: una silla partida en dos quedó
    «sobre» sí misma. Un apoyo tiene que empezar más abajo que lo que sostiene, y nada va sobre su mismo tipo."""
    objs = [_obj("o1", "mesa", 0.19, 0.75), _obj("o2", "caja", 0.6, 0.9, ancho=0.3),
            _obj("o3", "silla", 0.0, 0.6, x=2.0), _obj("o4", "silla", 0.55, 1.1, x=2.0, ancho=0.5)]
    e = dict(superficies=[], objetos=objs, paciente=None, candidatos_rcp=[], peligros=[],
             referencia=dict(tipo="camara", xy=[0.0, 0.0]), marco=dict(piso_fiable=True))
    sobre = {(a["de"], a["a"]) for a in em.grafo_escena(e)["aristas"] if a["rel"] == "sobre"}
    assert ("o2", "o1") in sobre and ("o1", "o2") not in sobre, sobre
    assert ("o4", "o3") not in sobre and ("o3", "piso") in sobre, sobre


def test_grafo_un_objeto_chico_no_sostiene_a_uno_grande():
    """Foto 917: el computador quedaba «sobre» un reloj chico, que tocaba su base un poco mejor que el escritorio."""
    objs = [_obj("o1", "escritorio", 0.81, 1.02, ancho=0.7), _obj("o2", "computador", 0.81, 1.26, ancho=0.4),
            _obj("o3", "reloj", 0.88, 1.01, ancho=0.14)]
    e = dict(superficies=[], objetos=objs, paciente=None, candidatos_rcp=[], peligros=[],
             referencia=dict(tipo="camara", xy=[0.0, 0.0]), marco=dict(piso_fiable=True))
    sobre = {(a["de"], a["a"]) for a in em.grafo_escena(e)["aristas"] if a["rel"] == "sobre"}
    assert ("o2", "o1") in sobre and ("o2", "o3") not in sobre, sobre


def test_grafo_con_gemelo_rotula_la_distancia_desde_el_paciente():
    """Con la zona buscada junto al gemelo, la distancia a la zona es desde el paciente, no desde la cámara."""
    m = escena(cajas=EN_PISO)
    masc = np.asarray(m["etiquetas"]) == 12
    m["valido"] = m["valido"] & ~masc
    m["mascara_personas"] = masc
    e, _ = em.construir_estado(m, {"paciente_xy": [0.45, 2.85]})
    g = em.grafo_escena(e, np.array([[0.0, 0.0, e["marco"]["altura_camara_m"]]]))
    zonas = [a for a in g["aristas"] if a["a"].startswith("z") and a["rel"].startswith("a ")]
    assert zonas and all(a["de"] == "paciente" for a in zonas), zonas
    assert any(n["id"] == "paciente" and "gemelo" in n["nombre"] for n in g["nodos"])


def test_procesar_escribe_archivos(tmp_path):
    np.savez_compressed(tmp_path / "mapas.npz", **escena())
    html = em.procesar(tmp_path)
    for f in ("estado_del_mundo.json", "foto_anotada.png", "mapa.png", "resultado.html"):
        assert (tmp_path / f).exists(), f
    assert Path(html).name == "resultado.html"


def test_nube_paciente_en_cama_su_silueta_no_cuenta_como_piso_usable():
    """Con el paciente sobre una cama, la dilatación de su silueta (para ver qué hay bajo él) no es la huella del
    paciente: huella_paciente queda vacía y ninguna zona de RCP cae sobre el colchón."""
    import nube_estado as ne
    m = escena()
    ok = m["valido"]
    nube = dict(puntos=m["puntos"][ok], colores=m["rgb"][ok], etiquetas=m["etiquetas"][ok],
                extrinsecos=np.eye(4)[:3][None], nombres_clases=m["nombres_clases"])
    estado, ex, *_ = ne.construir_estado_nube(nube, {})
    p = estado["paciente"]
    assert p is not None and p["sobre"]["categoria"] != "suelo", p
    assert ex["huella_paciente"].sum() == 0
    assert estado["candidatos_rcp"], "deberia haber alguna zona en el piso"
