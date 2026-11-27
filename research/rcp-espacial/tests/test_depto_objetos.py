"""Fase 4: un id por objeto, uniendo lo que ven distintas fotos (depto/objetos.py)."""
import numpy as np

from depto import objetos as ob


def caja(x0, y0, z0, nx=4, ny=4, nz=4):
    """Vóxeles (índices enteros) de una caja."""
    g = np.stack(np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij"), -1).reshape(-1, 3)
    return g + np.array([x0, y0, z0])


def obs(foto, clase, vox, n_px=1000, hist=None):
    return ob.Observacion(foto=foto, clase=clase, vox=np.asarray(vox, int), n_px=n_px, hist_gt=hist or {})


def particion(grupos, observaciones):
    return sorted(sorted((observaciones[i].foto, observaciones[i].clase, int(observaciones[i].vox[0, 0]))
                         for i in g) for g in grupos)


def test_cobertura_no_pasa_de_uno():
    a = obs("f1", "table", caja(0, 0, 0, 1, 1, 1))
    b = obs("f2", "table", caja(0, 0, 0, 3, 3, 3) - 1)      # 27 vóxeles alrededor del vóxel de a
    assert ob.cobertura(a, b) == 1.0
    assert 0 < ob.cobertura(b, a) <= 1.0


def test_la_misma_mesa_vista_desde_dos_fotos_es_un_objeto():
    o = [obs("f1", "table", caja(0, 0, 0)), obs("f2", "table", caja(1, 0, 0))]
    grupos, _ = ob.asociar(o)
    assert len(grupos) == 1


def test_dos_sillas_separadas_quedan_separadas():
    o = [obs("f1", "chair", caja(0, 0, 0)), obs("f1", "chair", caja(10, 0, 0)),
         obs("f2", "chair", caja(0, 0, 0)), obs("f2", "chair", caja(10, 0, 0))]
    grupos, _ = ob.asociar(o)
    assert len(grupos) == 2
    assert all(len({o[i].foto for i in g}) == 2 for g in grupos)


def test_clases_distintas_no_se_unen_pero_mesa_y_escritorio_si():
    o = [obs("f1", "table", caja(0, 0, 0)), obs("f2", "bed", caja(0, 0, 0))]
    assert len(ob.asociar(o)[0]) == 2
    o = [obs("f1", "table", caja(0, 0, 0)), obs("f2", "desk", caja(0, 0, 0))]
    assert len(ob.asociar(o)[0]) == 1


def test_nunca_se_unen_dos_objetos_de_la_misma_foto():
    # f2 ve una mesa larga que cubre dos mesas que f1 ve separadas: el grupo no puede juntar las dos de f1
    o = [obs("f1", "table", caja(0, 0, 0)), obs("f1", "table", caja(5, 0, 0)),
         obs("f2", "table", caja(0, 0, 0, 9, 4, 4))]
    grupos, _ = ob.asociar(o)
    for g in grupos:
        fotos = [o[i].foto for i in g]
        assert len(fotos) == len(set(fotos))


def test_un_enlace_ambiguo_queda_pendiente():
    # a (f1) calza igual de bien con dos objetos de f2: no se adivina
    a = obs("f1", "chair", caja(0, 0, 0, 2, 2, 2))
    b1 = obs("f2", "chair", caja(0, 0, 0, 2, 2, 2))
    b2 = obs("f2", "chair", caja(0, 0, 0, 2, 2, 2))
    grupos, info = ob.asociar([a, b1, b2])
    assert len(grupos) == 3
    assert info["pendientes"] >= 1


def test_poco_apoyo_no_une():
    o = [obs("f1", "lamp", caja(0, 0, 0, 1, 1, 2)), obs("f2", "lamp", caja(0, 0, 0, 1, 1, 2))]
    assert len(ob.asociar(o)[0]) == 2                     # 2 vóxeles < 5 de apoyo


def test_el_orden_no_cambia_la_particion():
    rng = np.random.default_rng(0)
    o = []
    for f in range(5):
        for x in (0, 8, 16):
            o.append(obs(f"f{f}", "chair", caja(x + int(rng.integers(0, 2)), 0, 0)))
        o.append(obs(f"f{f}", "table", caja(30, int(rng.integers(0, 2)), 0, 6, 6, 3)))
    ref = particion(ob.asociar(o)[0], o)
    for semilla in range(3):
        perm = np.random.default_rng(semilla + 1).permutation(len(o))
        oo = [o[i] for i in perm]
        assert particion(ob.asociar(oo)[0], oo) == ref


def test_separar_en_3d_parte_una_componente_con_dos_profundidades():
    pts = np.concatenate([np.random.default_rng(0).uniform(0, 0.3, (200, 3)),
                          np.random.default_rng(1).uniform(0, 0.3, (200, 3)) + [0, 2.0, 0]])
    etiquetas, n = ob.separar_3d(pts)
    assert n == 2
    assert len(set(etiquetas[:200])) == 1 and len(set(etiquetas[200:])) == 1


def test_objeto_global_resume_fotos_y_altura():
    o = [obs("f1", "table", caja(0, 0, 0, 4, 4, 8)), obs("f2", "table", caja(1, 0, 0, 4, 4, 8))]
    g = ob.objeto_global([0, 1], o, "o1")
    assert g["n_fotos"] == 2 and g["clase"] == "table"
    assert abs(g["altura_min_m"] - 0.05) < 1e-9 and abs(g["altura_max_m"] - 0.75) < 1e-9


def test_evaluacion_cuenta_aciertos_y_particiones():
    # instancia 7 vista por dos fotos y unida: acierto. Instancia 9 partida en dos globales: un acierto como mucho.
    o = [obs("f1", "table", caja(0, 0, 0), 1000, {7: 1000}), obs("f2", "table", caja(0, 0, 0), 1000, {7: 1000}),
         obs("f1", "chair", caja(10, 0, 0), 800, {9: 800}), obs("f2", "chair", caja(30, 0, 0), 800, {9: 800})]
    grupos = [[0, 1], [2], [3]]
    totales = {7: 2000, 9: 1600}
    ev = ob.evaluar(grupos, o, totales)
    assert ev["instancias"] == 2
    assert ev["aciertos"] == 1                             # la 9 queda con IoU 0,5 en cada parte: < 0,5 estricto no
    assert ev["globales_por_instancia"][9] == 2
