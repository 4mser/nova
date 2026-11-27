"""Fase 3 del modo departamento: ocupación con evidencia (log-odds) en el marco común."""
import numpy as np

from depto import unir

C = unir.CELDA


def bloque(x0, x1, y0, y1):
    """Centros de las celdas de un rectángulo (en m), como los entrega el núcleo de cada foto."""
    xs, ys = np.meshgrid(np.arange(x0, x1 - 1e-9, C) + C / 2, np.arange(y0, y1 - 1e-9, C) + C / 2)
    return np.stack([xs.ravel(), ys.ravel()], 1)


VACIO = np.zeros((0, 2))


def obs(foto, punto="A", libre=VACIO, ocupado=VACIO, peligro=VACIO):
    return {"foto": foto, "punto": punto, "libre": libre, "ocupado": ocupado, "peligro": peligro}


def estado_en(res, x, y):
    ix = int(np.floor((x - res["x0"]) / C))
    iy = int(np.floor((y - res["y0"]) / C))
    return int(res["estado"][iy, ix])


def test_libre_necesita_dos_fotos():
    a = bloque(0, 1, 0, 1)
    sola = unir.fusionar([obs("f1", libre=a)])
    assert estado_en(sola, 0.5, 0.5) == unir.DESCONOCIDO
    dos = unir.fusionar([obs("f1", libre=a), obs("f2", libre=a)])
    assert estado_en(dos, 0.5, 0.5) == unir.LIBRE


def test_una_vista_ocupada_le_gana_a_una_libre_pero_no_a_tres():
    a = bloque(0, 1, 0, 1)
    uno_a_uno = unir.fusionar([obs("f1", libre=a), obs("f2", ocupado=a)])
    assert estado_en(uno_a_uno, 0.5, 0.5) == unir.OCUPADO
    tres_a_uno = unir.fusionar([obs("f1", libre=a), obs("f2", libre=a), obs("f3", libre=a), obs("f4", ocupado=a)])
    assert estado_en(tres_a_uno, 0.5, 0.5) == unir.LIBRE
    assert tres_a_uno["conflictos"]["celdas"] == len(a)


def test_el_peligro_veta_aunque_la_mayoria_diga_libre():
    a = bloque(0, 1, 0, 1)
    res = unir.fusionar([obs("f1", libre=a), obs("f2", libre=a), obs("f3", libre=a), obs("f4", peligro=a[:4])])
    assert estado_en(res, a[0, 0], a[0, 1]) == unir.PELIGRO
    assert estado_en(res, 0.9, 0.9) == unir.LIBRE


def test_una_foto_cuenta_una_vez_por_celda():
    """El núcleo entrega 4 subpuntos por celda: no pueden valer 4 votos."""
    a = bloque(0, 0.5, 0, 0.5)
    sub = np.concatenate([a + [dx, dy] for dx in (-0.012, 0.012) for dy in (-0.012, 0.012)])
    res = unir.fusionar([obs("f1", libre=sub)])
    assert estado_en(res, 0.25, 0.25) == unir.DESCONOCIDO
    assert res["n_libre"].max() == 1


def test_puntos_de_captura_se_cuentan_aparte():
    a = bloque(0, 1, 0, 1)
    res = unir.fusionar([obs("f1", "A", libre=a), obs("f2", "A", libre=a)], min_puntos_libre=2)
    assert estado_en(res, 0.5, 0.5) == unir.DESCONOCIDO
    res = unir.fusionar([obs("f1", "A", libre=a), obs("f2", "B", libre=a)], min_puntos_libre=2)
    assert estado_en(res, 0.5, 0.5) == unir.LIBRE


def test_resumen_cuenta_areas_y_conflictos():
    a, b = bloque(0, 1, 0, 1), bloque(1, 1.5, 0, 1)
    res = unir.fusionar([obs("f1", libre=a, ocupado=b), obs("f2", libre=np.concatenate([a, b]))])
    r = res["resumen"]
    assert abs(r["libre_m2"] - 1.0) < 1e-9 and abs(r["ocupado_m2"] - 0.5) < 1e-9
    assert res["conflictos"]["celdas"] == len(b)
    assert res["conflictos"]["quedaron"]["ocupado"] == len(b)


def test_codigos_iguales_a_mapa_vivo():
    import mapa_vivo
    assert (unir.DESCONOCIDO, unir.LIBRE, unir.OCUPADO, unir.PELIGRO) == (
        mapa_vivo.DESCONOCIDO, mapa_vivo.LIBRE, mapa_vivo.OCUPADO, mapa_vivo.PELIGRO)


def test_como_v0_deja_ganar_a_lo_ocupado_y_libre_con_una_foto():
    a = bloque(0, 1, 0, 1)
    res = unir.como_v0([obs("f1", libre=a), obs("f2", libre=a), obs("f3", libre=a), obs("f4", ocupado=a[:10])])
    assert estado_en(res, a[0, 0], a[0, 1]) == unir.OCUPADO
    sola = unir.como_v0([obs("f1", libre=a)])
    assert estado_en(sola, 0.5, 0.5) == unir.LIBRE


def test_piso_a_comun_con_la_identidad_y_un_giro():
    R, O = np.eye(3), np.zeros(3)
    M = np.eye(4)
    assert np.allclose(unir.piso_a_comun([[1.0, 2.0]], R, O, M), [[1.0, 2.0]])
    M[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]          # 90° antihorario visto desde arriba
    M[:3, 3] = [0.5, 0, 0]
    assert np.allclose(unir.piso_a_comun([[1.0, 0.0]], R, O, M), [[0.5, 1.0]])
    assert unir.piso_a_comun(np.zeros((0, 2)), R, O, M).shape == (0, 2)


def test_el_orden_de_las_fotos_no_cambia_el_resultado():
    # 11 fotos libres y 5 ocupadas sobre la misma celda. Con saturación paso a paso decidía el orden (libres
    # primero: -6 y después +10 = +4, ocupado; ocupadas primero: +8 y después -11 = -3, libre). Astra, 26-11.
    # Con la suma completa y la saturación al final: 11 × (-1) + 5 × 2 = -1, libre en los dos órdenes.
    a = bloque(0, 0.05, 0, 0.05)
    libres = [obs(f"l{i}", libre=a) for i in range(11)]
    ocupadas = [obs(f"o{i}", ocupado=a) for i in range(5)]
    r1 = unir.fusionar(libres + ocupadas)
    r2 = unir.fusionar(ocupadas + libres)
    assert np.array_equal(r1["estado"], r2["estado"])
    assert np.array_equal(r1["L"], r2["L"])
    assert estado_en(r1, 0.025, 0.025) == unir.LIBRE
