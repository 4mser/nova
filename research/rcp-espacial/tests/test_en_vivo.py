"""Tests del puerto en vivo, del lado del PC: cuadros simulados en vez del celular."""
import http.client
import io
import json
import sys
import threading
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import en_vivo  # noqa: E402


def jpg(color=(200, 30, 30), tam=(40, 30), focal35=None):
    buf = io.BytesIO()
    img = Image.new("RGB", tam, color)
    if focal35:
        exif = Image.Exif()
        exif[0xA405] = focal35
        img.save(buf, "JPEG", exif=exif.tobytes())
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def servidor(tmp_path):
    inicial = tmp_path / "foto_a.jpg"
    inicial.write_bytes(jpg((10, 120, 10)))
    vivo = en_vivo.Vivo(tmp_path / "fotos", inicial)
    srv = en_vivo.crear_servidor(vivo, puerto=0)
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield vivo, srv.server_address[1], tmp_path
    srv.shutdown()
    srv.server_close()


def pedir(puerto, metodo, ruta, cuerpo=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    c.request(metodo, ruta, body=cuerpo)
    r = c.getresponse()
    datos = r.read()
    c.close()
    return r.status, datos


def test_paginas(servidor):
    _, puerto, _ = servidor
    s, html = pedir(puerto, "GET", "/")
    assert s == 200 and "En vivo" in html.decode()
    s, html = pedir(puerto, "GET", "/celular")
    assert s == 200 and "getUserMedia" in html.decode()
    assert pedir(puerto, "GET", "/no-existe")[0] == 404


def test_imagen_inicial(servidor):
    _, puerto, tmp = servidor
    s, datos = pedir(puerto, "GET", "/api/imagen")
    assert s == 200 and datos == (tmp / "foto_a.jpg").read_bytes()


def test_cuadro_actualiza_estado(servidor):
    _, puerto, _ = servidor
    est = json.loads(pedir(puerto, "GET", "/api/estado")[1])
    assert est["conectado"] is False and est["cuadros"] == 0
    assert pedir(puerto, "POST", "/api/cuadro?rumbo=80.5&cabeceo=12.0", jpg())[0] == 204
    est = json.loads(pedir(puerto, "GET", "/api/estado")[1])
    assert est["conectado"] is True and est["cuadros"] == 1
    assert est["orientacion"] == {"rumbo": 80.5, "cabeceo": 12.0}
    assert pedir(puerto, "POST", "/api/cuadro?rumbo=nada&cabeceo=1", jpg())[0] == 204   # se ignora, no rompe
    assert pedir(puerto, "POST", "/api/cuadro?rumbo=nan&cabeceo=1", jpg())[0] == 204
    assert json.loads(pedir(puerto, "GET", "/api/estado")[1])["orientacion"] == {"rumbo": 80.5, "cabeceo": 12.0}


def test_rechaza_lo_que_no_es_jpeg(servidor):
    _, puerto, _ = servidor
    assert pedir(puerto, "POST", "/api/cuadro", b"hola")[0] == 400
    assert pedir(puerto, "POST", "/api/foto", b"\x89PNG....")[0] == 400


def test_rechaza_cuerpos_grandes(servidor):
    _, puerto, _ = servidor
    grande = b"\xff\xd8" + b"0" * (en_vivo.MAX_CUADRO + 10)
    assert pedir(puerto, "POST", "/api/cuadro", grande)[0] == 413


def test_mjpeg_entrega_el_ultimo_cuadro(servidor):
    _, puerto, _ = servidor
    cuadro = jpg((1, 2, 3))
    pedir(puerto, "POST", "/api/cuadro", cuadro)
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    c.request("GET", "/api/en-vivo.mjpg")
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type").startswith("multipart/x-mixed-replace")
    leido = b""
    while cuadro not in leido:
        trozo = r.read1(4096)
        assert trozo, "el flujo se corto antes del cuadro"
        leido += trozo
    c.close()


def test_foto_se_guarda_y_pasa_a_ser_la_imagen(servidor):
    vivo, puerto, tmp = servidor
    foto = jpg((50, 60, 70), tam=(400, 300), focal35=26)
    s, datos = pedir(puerto, "POST", "/api/foto", foto)
    assert s == 200
    j = json.loads(datos)
    guardada = tmp / "fotos" / j["nombre"]
    assert guardada.read_bytes() == foto                     # tal cual, con su EXIF
    assert j["ancho"] == 400 and j["alto"] == 300
    assert j["fov_x"] == pytest.approx(67.3, abs=0.3)       # 26 mm equivalentes, 4:3 apaisada
    assert pedir(puerto, "GET", "/api/imagen")[1] == foto
    est = json.loads(pedir(puerto, "GET", "/api/estado")[1])
    assert est["imagen"] == j["nombre"] and est["n_imagen"] == 1


def test_foto_sin_exif_lo_dice(servidor):
    _, puerto, _ = servidor
    j = json.loads(pedir(puerto, "POST", "/api/foto", jpg(tam=(64, 48)))[1])
    assert j["fov_x"] is None


def test_foto_lleva_orientacion_y_sesion_y_avisa_a_la_guia(servidor):
    vivo, puerto, _ = servidor
    llegadas = []
    vivo.al_guardar = llegadas.append
    s, datos = pedir(puerto, "POST", "/api/foto?sesion=abc&rumbo=33.5&cabeceo=14.25", jpg(focal35=13))
    j = json.loads(datos)
    assert s == 200 and j["rumbo"] == 33.5 and j["cabeceo"] == 14.25 and j["sesion"] == "abc"
    assert j["focal35"] == 13
    assert llegadas and llegadas[0]["nombre"] == j["nombre"]


def test_si_la_guia_falla_la_foto_igual_responde(servidor):
    vivo, puerto, tmp = servidor

    def romper(info):
        raise RuntimeError("falla de prueba")
    vivo.al_guardar = romper
    s, datos = pedir(puerto, "POST", "/api/foto", jpg())
    assert s == 200 and (tmp / "fotos" / json.loads(datos)["nombre"]).exists()


def test_guia_y_mapa_publicados(servidor):
    vivo, puerto, _ = servidor
    assert json.loads(pedir(puerto, "GET", "/api/guia")[1])["tipo"] == "primera"
    assert json.loads(pedir(puerto, "GET", "/api/mapa")[1]) is None
    vivo.publicar({"tipo": "girar", "mensaje": "gira"}, {"nx": 2})
    assert json.loads(pedir(puerto, "GET", "/api/guia")[1])["mensaje"] == "gira"
    assert json.loads(pedir(puerto, "GET", "/api/mapa")[1]) == {"nx": 2}


def test_la_orientacion_queda_al_lado_de_la_foto(servidor):
    _, puerto, tmp = servidor
    j = json.loads(pedir(puerto, "POST", "/api/foto?sesion=s9&rumbo=12&cabeceo=20", jpg())[1])
    lado = json.loads((tmp / "fotos" / j["nombre"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert lado["rumbo"] == 12.0 and lado["cabeceo"] == 20.0 and lado["sesion"] == "s9"


def test_nube_3d_se_sirve_tal_cual(servidor):
    vivo, puerto, _ = servidor
    assert pedir(puerto, "GET", "/api/nube.bin")[0] == 404
    vivo.publicar({"tipo": "girar"}, {"nx": 1}, b"abc" * 5)
    assert pedir(puerto, "GET", "/api/nube.bin") == (200, b"abc" * 5)


def test_modo_depto_apagado_por_defecto(servidor):
    _, puerto, _ = servidor
    html = pedir(puerto, "GET", "/celular")[1].decode()
    assert "const DEPTO = false;" in html


def test_modo_depto_muestra_pieza_y_puerta(servidor):
    vivo, puerto, _ = servidor
    vivo.depto = True
    html = pedir(puerto, "GET", "/celular")[1].decode()
    assert "const DEPTO = true;" in html and 'id="pieza"' in html and 'id="puerta"' in html


def test_foto_guarda_pieza_punto_y_puerta(servidor):
    _, puerto, tmp = servidor
    s, datos = pedir(puerto, "POST", "/api/foto?sesion=s&rumbo=1&cabeceo=30&pieza=cocina&punto=B&puerta=1", jpg())
    j = json.loads(datos)
    assert s == 200 and j["pieza"] == "cocina" and j["punto"] == "B" and j["puerta"] is True
    lado = json.loads((tmp / "fotos" / j["nombre"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert lado["pieza"] == "cocina" and lado["puerta"] is True


def test_foto_sin_campos_de_depto_queda_igual_que_antes(servidor):
    _, puerto, _ = servidor
    j = json.loads(pedir(puerto, "POST", "/api/foto?sesion=s&rumbo=1&cabeceo=30", jpg())[1])
    assert "pieza" not in j and "punto" not in j and "puerta" not in j


def test_pieza_se_limpia(servidor):
    _, puerto, _ = servidor
    j = json.loads(pedir(puerto, "POST", "/api/foto?pieza=%3Cscript%3Ecocina%20grande" + "x" * 80, jpg())[1])
    assert "<" not in j["pieza"] and len(j["pieza"]) <= 40 and j["pieza"].startswith("scriptcocina grande")
