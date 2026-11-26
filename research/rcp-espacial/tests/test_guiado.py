"""Tests del escaneo guiado v0: planificador (girar en el lugar) y mapa en vivo (unir grillas del piso por rumbo).

Todo en CPU con numpy; ninguna red neuronal.
"""
import base64
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mapa_vivo as mv  # noqa: E402
import planificador as pl  # noqa: E402

FOV = 89.9   # gran angular del S26 FE en vertical (13 mm equivalentes)


# ---------------------------------------------------------------- planificador

def test_sin_fotos_pide_la_primera():
    g = pl.siguiente([], [], FOV)
    assert g["tipo"] == "primera" and g["cabeceo"] == pl.CABECEO_META


def test_primera_foto_pide_girar_a_la_derecha_con_traslape():
    g = pl.siguiente([10.0], [30.0], FOV)
    assert g["tipo"] == "girar"
    # borde derecho de la foto en 10 + 45 = 55; la nueva comparte 30 % del FOV: centro en 55 + 0,2 * 90 = 73
    assert g["rumbo"] == pytest.approx(10 + FOV / 2 + FOV * (0.5 - pl.TRASLAPE), abs=1.5)
    assert g["giro"] == pytest.approx(g["rumbo"] - 10, abs=1e-6)
    assert g["cabeceo"] == pytest.approx(30.0)
    assert "derecha" in g["mensaje"]


def test_el_traslape_con_la_anterior_es_el_pedido():
    g = pl.siguiente([0.0], [15.0], FOV)
    compartido = FOV - (g["rumbo"] - 0.0)
    assert compartido / FOV == pytest.approx(pl.TRASLAPE, abs=0.02)


def test_vuelta_completa_termina_la_ronda():
    rumbos = [0.0]
    for _ in range(10):
        g = pl.siguiente(rumbos, [15.0] * len(rumbos), FOV)
        if g["tipo"] != "girar":
            break
        rumbos.append(g["rumbo"])
    assert g["tipo"] == "vuelta_completa"
    assert 5 <= len(rumbos) <= 7                     # 360 / (0,7 * 90) = 5,7
    assert pl.cubiertos(rumbos, FOV).all()


def test_cabeceo_objetivo_se_acota():
    assert pl.siguiente([0.0], [70.0], FOV)["cabeceo"] == pl.CABECEO[1]
    assert pl.siguiente([0.0], [-20.0], FOV)["cabeceo"] == pl.CABECEO[0]


def test_rumbo_envuelve_en_360():
    g = pl.siguiente([350.0], [15.0], FOV)
    assert 0 <= g["rumbo"] < 360
    assert g["giro"] == pytest.approx(FOV / 2 + FOV * (0.5 - pl.TRASLAPE), abs=1.5)


# ---------------------------------------------------------------- mapa en vivo

def test_pose_de_camara_girando_el_cuerpo():
    """El celular va ~30 cm delante del eje del cuerpo: al girar 90 a la derecha, la camara se corre."""
    x, y = mv.posicion_camara(0.0, radio=0.3)
    assert (x, y) == pytest.approx((0.0, 0.0))
    x, y = mv.posicion_camara(90.0, radio=0.3)
    assert (x, y) == pytest.approx((0.3, -0.3), abs=1e-9)


def test_puntos_de_una_toma_al_marco_del_mapa():
    xy = np.array([[0.0, 1.0]])                      # 1 m delante de la camara de esa toma
    assert mv.al_mapa(xy, 0.0, radio=0.3)[0] == pytest.approx([0.0, 1.0])
    assert mv.al_mapa(xy, 90.0, radio=0.3)[0] == pytest.approx([1.3, -0.3], abs=1e-9)


def grilla_toma(libre_xy=(), ocupado_xy=(), x0=-2.0, y0=-1.0, nx=80, ny=100):
    g = {"x0": x0, "y0": y0, "nx": nx, "ny": ny, "libre": np.zeros((ny, nx), bool),
         "ocupado": np.zeros((ny, nx), bool), "peligro": np.zeros((ny, nx), bool)}
    for clave, pts in (("libre", libre_xy), ("ocupado", ocupado_xy)):
        for x, y in pts:
            g[clave][int((y - y0) / mv.CELDA), int((x - x0) / mv.CELDA)] = True
    return g


def celda(mapa, x, y):
    cod = np.frombuffer(base64.b64decode(mapa["codigos"]), np.uint8).reshape(mapa["ny"], mapa["nx"])
    return int(cod[int((y - mapa["y0"]) // mapa["celda"]), int((x - mapa["x0"]) // mapa["celda"])])


def test_fusion_ocupado_gana_y_lo_no_visto_es_desconocido():
    a = grilla_toma(libre_xy=[(0.02, 1.02), (0.52, 1.52)])
    b = grilla_toma(ocupado_xy=[(0.52, 1.52)])
    mapa = mv.fusionar([{"rumbo": 0.0, "grilla": a}, {"rumbo": 0.0, "grilla": b}], radio=0.3)
    assert celda(mapa, 0.02, 1.02) == mv.LIBRE
    assert celda(mapa, 0.52, 1.52) == mv.OCUPADO
    assert celda(mapa, -0.48, 1.02) == mv.DESCONOCIDO
    assert len(mapa["camaras"]) == 2


def test_fusion_gira_cada_toma_segun_su_rumbo():
    """Lo libre 1 m delante de una toma girada 90 a la derecha queda a la derecha en el mapa."""
    t = grilla_toma(libre_xy=[(0.02, 1.02)])
    mapa = mv.fusionar([{"rumbo": 10.0, "grilla": grilla_toma()}, {"rumbo": 100.0, "grilla": t}], radio=0.0)
    assert celda(mapa, 1.02, -0.02) == mv.LIBRE   # (0,1) girado 90 a la derecha -> (1,0)


def test_tomas_sin_procesar_aparecen_como_camaras():
    mapa = mv.fusionar([{"rumbo": 0.0, "grilla": None}, {"rumbo": 60.0, "grilla": None}], radio=0.3)
    assert len(mapa["camaras"]) == 2 and mapa["fotos_en_mapa"] == 0
    assert mapa["camaras"][1]["rumbo"] == pytest.approx(60.0)


def test_zona_de_rcp_aparece_en_el_mapa_unido():
    """Piso libre de 2,5 x 2,4 m repartido entre dos tomas: la de la izquierda sola (1 m de ancho) no tiene
    espacio para una zona; juntas si caben los 2,0 x 1,3 m."""
    xs = np.arange(-1.0, 1.5, mv.CELDA) + 0.01
    ys = np.arange(0.5, 2.9, mv.CELDA) + 0.01
    izquierda = [(x, y) for x in xs if x < 0 for y in ys]
    derecha = [(x, y) for x in xs if x >= 0 for y in ys]
    a = grilla_toma(libre_xy=izquierda)
    b = grilla_toma(libre_xy=derecha)
    solo_a = mv.fusionar([{"rumbo": 0.0, "grilla": a}], radio=0.0)
    juntas = mv.fusionar([{"rumbo": 0.0, "grilla": a}, {"rumbo": 0.0, "grilla": b}], radio=0.0)
    assert solo_a["zonas"] == []
    assert juntas["zonas"] and not juntas["zonas"][0]["espacio_justo"]


def test_toma_girada_no_deja_hoyos():
    """Al girar 37 grados una grilla llena, el mapa queda lleno (sin celdas sueltas sin marcar)."""
    xs = np.arange(-0.5, 0.5, mv.CELDA) + 0.025
    ys = np.arange(0.5, 1.5, mv.CELDA) + 0.025
    t = grilla_toma(libre_xy=[(x, y) for x in xs for y in ys])
    mapa = mv.fusionar([{"rumbo": 0.0, "grilla": grilla_toma()}, {"rumbo": 37.0, "grilla": t}], radio=0.0)
    cod = np.frombuffer(base64.b64decode(mapa["codigos"]), np.uint8).reshape(mapa["ny"], mapa["nx"])
    from scipy import ndimage
    libre = cod == mv.LIBRE
    hoyos = ndimage.binary_fill_holes(libre) & ~libre
    assert libre.sum() > 300 and hoyos.sum() == 0


# ---------------------------------------------------------------- escaneo (sin Kaggle)

class VivoFalso:
    def __init__(self, carpeta):
        self.carpeta = Path(carpeta)
        self.publicado = []

    def publicar(self, guia, mapa, nube=None):
        self.publicado.append((guia, mapa))


def test_escaneo_sin_procesar_guia_al_tiro(tmp_path):
    import guiado
    vivo = VivoFalso(tmp_path)
    e = guiado.Escaneo(vivo, procesar=False)
    assert vivo.publicado[-1][0]["tipo"] == "primera"
    e.nueva_foto({"nombre": "a.jpg", "rumbo": 100.0, "cabeceo": 15.0, "sesion": "s1", "fov_x": FOV, "focal35": 13})
    guia, mapa = vivo.publicado[-1]
    assert guia["tipo"] == "girar" and guia["giro"] > 0
    assert guia["rumbo_mapa"] == pytest.approx(guia["giro"])
    assert guia["tomas"][0]["estado"] == "en cola" and guia["avisos"] == []
    assert len(mapa["camaras"]) == 1 and mapa["fotos_en_mapa"] == 0
    assert e.cola.qsize() == 1


def test_escaneo_avisa_sesion_nueva_y_foto_sin_orientacion(tmp_path):
    import guiado
    vivo = VivoFalso(tmp_path)
    e = guiado.Escaneo(vivo, procesar=False)
    e.nueva_foto({"nombre": "a.jpg", "rumbo": 0.0, "cabeceo": 15.0, "sesion": "s1", "fov_x": FOV, "focal35": 13})
    e.nueva_foto({"nombre": "b.jpg", "rumbo": 70.0, "cabeceo": 15.0, "sesion": "s2", "fov_x": FOV, "focal35": 13})
    e.nueva_foto({"nombre": "c.jpg", "rumbo": None, "cabeceo": None, "sesion": "s2", "fov_x": FOV, "focal35": 13})
    avisos = " ".join(vivo.publicado[-1][0]["avisos"])
    assert "recargo" in avisos and "sin orientacion" in avisos
    assert vivo.publicado[-1][0]["n_fotos"] == 3 and len(vivo.publicado[-1][1]["camaras"]) == 2


def test_escaneo_mete_la_grilla_procesada_al_mapa(tmp_path):
    import guiado
    vivo = VivoFalso(tmp_path)
    e = guiado.Escaneo(vivo, procesar=False)
    e.nueva_foto({"nombre": "a.jpg", "rumbo": 0.0, "cabeceo": 15.0, "sesion": "s1", "fov_x": FOV, "focal35": 13})
    toma = e.cola.get_nowait()
    e.marcar(toma, estado="lista", grilla=grilla_toma(libre_xy=[(0.02, 1.02)]))
    guia, mapa = vivo.publicado[-1]
    assert guia["tomas"][0]["estado"] == "lista" and mapa["fotos_en_mapa"] == 1
    assert celda(mapa, 0.02, 1.02) == mv.LIBRE


def test_maqueta_3d_gira_cada_nube_como_su_grilla():
    nube = {"xyz": np.array([[0.0, 1.0, 0.5]], np.float32), "rgb": np.array([[10, 20, 30]], np.uint8)}
    assert mv.unir_nubes([{"rumbo": 5.0, "nube": None}]) is None
    u = mv.unir_nubes([{"rumbo": 10.0, "nube": nube}, {"rumbo": 100.0, "nube": nube}], radio=0.0)
    assert u["n"] == 2
    xyz = np.frombuffer(u["bytes"], np.float32, 6).reshape(2, 3)
    rgb = np.frombuffer(u["bytes"], np.uint8, 6, offset=24).reshape(2, 3)
    assert xyz[0] == pytest.approx([0.0, 1.0, 0.5], abs=1e-6)
    assert xyz[1] == pytest.approx([1.0, 0.0, 0.5], abs=1e-6)     # 90 a la derecha, la altura no cambia
    assert (rgb == [10, 20, 30]).all()


def test_escaneo_publica_la_nube_cuando_vuelve_una_foto(tmp_path):
    import guiado

    class ConNube(VivoFalso):
        def publicar(self, guia, mapa, nube=None):
            self.publicado.append((guia, mapa, nube))
    vivo = ConNube(tmp_path)
    e = guiado.Escaneo(vivo, procesar=False)
    e.nueva_foto({"nombre": "a.jpg", "rumbo": 0.0, "cabeceo": 15.0, "sesion": "s1", "fov_x": FOV, "focal35": 13})
    assert vivo.publicado[-1][1]["nube"] == {"n": 0, "version": 0} and vivo.publicado[-1][2] is None
    nube = {"xyz": np.zeros((5, 3), np.float32), "rgb": np.zeros((5, 3), np.uint8)}
    e.marcar(e.cola.get_nowait(), estado="lista", grilla=grilla_toma(), nube=nube)
    _, mapa, datos = vivo.publicado[-1]
    assert mapa["nube"] == {"n": 5, "version": 1} and len(datos) == 5 * 15


def test_retomar_recupera_la_ultima_ronda(tmp_path):
    """Tras un reinicio: las fotos de la ultima sesion vuelven; las ya procesadas entran listas, el resto a la cola."""
    import json as _json
    import guiado
    fotos, res = tmp_path / "fotos", tmp_path / "resultados"
    fotos.mkdir()
    for nombre, rumbo, sesion in (("vivo_1.jpg", 0.0, "vieja"), ("vivo_2.jpg", 10.0, "s"), ("vivo_3.jpg", 70.0, "s")):
        (fotos / nombre).with_suffix(".json").write_text(_json.dumps(
            {"nombre": nombre, "rumbo": rumbo, "cabeceo": 9.0, "sesion": sesion, "fov_x": FOV, "focal35": 13}))
    lista = res / "vivo_2"
    lista.mkdir(parents=True)
    (lista / "info.json").write_text(_json.dumps({"nombre": "vivo_2"}))
    (lista / "visor_nube.bin").write_bytes(b"")
    guiado.grilla_de, guiado.nube_de, originales = (lambda d: grilla_toma(libre_xy=[(0.02, 1.02)]),
                                                     lambda d: {"xyz": np.zeros((3, 3), np.float32),
                                                                "rgb": np.zeros((3, 3), np.uint8)},
                                                     (guiado.grilla_de, guiado.nube_de))
    try:
        vivo = VivoFalso(fotos)
        e = guiado.Escaneo(vivo, procesar=False)
        assert e.retomar(res) == 2
    finally:
        guiado.grilla_de, guiado.nube_de = originales
    guia, mapa = vivo.publicado[-1]
    assert [t["estado"] for t in guia["tomas"]] == ["lista", "en cola"]
    assert mapa["fotos_en_mapa"] == 1 and mapa["nube"]["n"] == 3
    assert e.cola.qsize() == 1 and e.cola.get_nowait()["nombre"] == "vivo_3.jpg"


def test_fotos_con_piso_dudoso_quedan_fuera_del_mapa(tmp_path):
    """Datos del 25-11: alturas 1,75 / 1,65 / 1,01 (solo geometria) / 1,57 / 0,00. Las dos raras no entran."""
    import guiado
    datos = [(1.75, "etiquetas de piso"), (1.65, "etiquetas de piso"), (1.01, "geometria"),
             (1.57, "etiquetas de piso"), (0.0, "geometria")]
    tomas = []
    for k, (h, metodo) in enumerate(datos):
        g = grilla_toma(libre_xy=[(0.02, 1.02)])
        g.update(altura_camara=h, metodo_piso=metodo)
        tomas.append({"nombre": f"f{k}", "grilla": g})
    assert set(guiado.pisos_dudosos(tomas)) == {"f2", "f4"}
    vivo = VivoFalso(tmp_path)
    e = guiado.Escaneo(vivo, procesar=False)
    for k, (h, metodo) in enumerate(datos):
        e.nueva_foto({"nombre": f"f{k}", "rumbo": 60.0 * k, "cabeceo": 9.0, "sesion": "s", "fov_x": FOV, "focal35": 13})
    while not e.cola.empty():
        t = e.cola.get_nowait()
        g = grilla_toma(libre_xy=[(0.02, 1.02)])
        g.update(altura_camara=datos[int(t["nombre"][1])][0], metodo_piso=datos[int(t["nombre"][1])][1])
        e.marcar(t, estado="lista", grilla=g)
    guia, mapa = vivo.publicado[-1]
    assert mapa["fotos_en_mapa"] == 3
    assert [t["estado"] for t in guia["tomas"]] == ["lista", "lista", "lista, fuera del mapa", "lista",
                                                    "lista, fuera del mapa"]
    assert sum("fuera del mapa" in a for a in guia["avisos"]) == 2
