"""Fase 1 del modo departamento: de una carpeta de fotos a un manifiesto por pieza."""
import csv
import json

from PIL import Image

from depto import ingestar


def foto(ruta, focal35=None, lado=(40, 30)):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", lado, (120, 120, 120))
    exif = Image.Exif()
    if focal35 is not None:
        exif.get_ifd(0x8769)[0xA405] = focal35
    im.save(ruta, exif=exif)
    return ruta


def lado_json(ruta, **datos):
    ruta.with_suffix(".json").write_text(json.dumps({"nombre": ruta.name, **datos}), encoding="utf-8")


def leer(manifiesto):
    with open(manifiesto, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_subcarpetas_dan_la_pieza(tmp_path):
    foto(tmp_path / "cocina" / "a.jpg")
    foto(tmp_path / "living" / "b.jpg")
    filas = ingestar.armar(tmp_path)
    assert [(f["foto"], f["pieza"]) for f in filas] == [("cocina/a.jpg", "cocina"), ("living/b.jpg", "living")]


def test_json_del_celular_trae_rumbo_cabeceo_y_manda_sobre_la_carpeta(tmp_path):
    f = foto(tmp_path / "cocina" / "a.jpg")
    lado_json(f, rumbo=50.9, cabeceo=24.4, fov_x=89.92, focal35=13, sesion="s1", pieza="living", punto="B",
              puerta=True)
    (fila,) = ingestar.armar(tmp_path)
    assert fila["pieza"] == "living" and fila["punto"] == "B" and fila["es_puerta"] is True
    assert fila["rumbo"] == 50.9 and fila["cabeceo"] == 24.4 and fila["fov_x"] == 89.92 and fila["focal35"] == 13
    assert fila["sesion"] == "s1" and fila["origen"] == "json"


def test_sin_json_usa_el_exif_y_deja_vacio_lo_que_no_sabe(tmp_path):
    foto(tmp_path / "a.jpg", focal35=26)
    (fila,) = ingestar.armar(tmp_path)
    assert fila["focal35"] == 26 and fila["rumbo"] is None and fila["pieza"] == "" and fila["origen"] == "exif"


def test_filtro_por_sesion_y_pieza_punto_por_defecto(tmp_path):
    a, b = foto(tmp_path / "a.jpg"), foto(tmp_path / "b.jpg")
    lado_json(a, sesion="ronda", rumbo=0.0)
    lado_json(b, sesion="otra", rumbo=0.0)
    filas = ingestar.armar(tmp_path, sesion="ronda", pieza="cocina", punto="A")
    assert [(f["foto"], f["pieza"], f["punto"]) for f in filas] == [("a.jpg", "cocina", "A")]


def test_avisa_si_se_mezclan_lentes(tmp_path):
    a, b = foto(tmp_path / "a.jpg"), foto(tmp_path / "b.jpg")
    lado_json(a, focal35=13)
    lado_json(b, focal35=26)
    avisos = ingestar.revisar(ingestar.armar(tmp_path))
    assert any("lentes" in x for x in avisos)


def test_avisa_fotos_sin_pieza(tmp_path):
    foto(tmp_path / "a.jpg")
    avisos = ingestar.revisar(ingestar.armar(tmp_path))
    assert any("sin pieza" in x for x in avisos)


def test_escribir_y_no_pisar_un_manifiesto_editado_a_mano(tmp_path):
    foto(tmp_path / "cocina" / "a.jpg")
    salida = tmp_path / "manifiesto.csv"
    ingestar.escribir(ingestar.armar(tmp_path), salida)
    filas = leer(salida)
    assert filas[0]["foto"] == "cocina/a.jpg" and filas[0]["es_puerta"] == "0"
    assert list(filas[0]) == ingestar.COLUMNAS
    try:
        ingestar.escribir(ingestar.armar(tmp_path), salida)
    except FileExistsError:
        pass
    else:
        raise AssertionError("pisó un manifiesto existente sin --forzar")
    ingestar.escribir(ingestar.armar(tmp_path), salida, forzar=True)


def test_cli(tmp_path):
    foto(tmp_path / "cocina" / "a.jpg")
    salida = tmp_path / "m.csv"
    assert ingestar.main([str(tmp_path), "--salida", str(salida)]) == 0
    assert leer(salida)[0]["pieza"] == "cocina"


def test_ignora_lo_que_no_es_foto_y_el_propio_manifiesto(tmp_path):
    foto(tmp_path / "a.jpg")
    (tmp_path / "notas.txt").write_text("x")
    (tmp_path / "a.json").write_text(json.dumps({"rumbo": 1.0}))
    filas = ingestar.armar(tmp_path)
    assert [f["foto"] for f in filas] == ["a.jpg"]


def test_manifiesto_en_otra_carpeta_apunta_bien_a_las_fotos(tmp_path):
    f = foto(tmp_path / "fotos" / "a.jpg")
    lado_json(f, rumbo=10.5, cabeceo=30.0, puerta=True)
    salida = tmp_path / "trabajo" / "m.csv"
    assert ingestar.main([str(tmp_path / "fotos"), "--salida", str(salida), "--pieza", "cocina"]) == 0
    (fila,) = ingestar.leer(salida)
    assert fila["foto"] == "../fotos/a.jpg" and fila["ruta"] == f.resolve()
    assert fila["rumbo"] == 10.5 and fila["es_puerta"] is True and fila["pieza"] == "cocina"
