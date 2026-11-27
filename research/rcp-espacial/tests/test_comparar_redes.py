"""Comparación de MoGe-2 y Mask2Former contra la verdad de los renders (publico/comparar_redes.py)."""
import numpy as np

from publico import comparar_redes as cr


def test_profundidad_con_y_sin_escala():
    gt = np.full((4, 4), 2.0)
    pred = np.full((4, 4), 2.2)                      # 10 % más lejos en todo
    r = cr.profundidad(pred, np.ones((4, 4), bool), gt)
    assert abs(r["rel_mediana"] - 0.10) < 1e-6
    assert abs(r["escala"] - 2.0 / 2.2) < 1e-6
    assert r["rel_mediana_escalada"] < 1e-6
    assert r["n"] == 16


def test_iou_y_matriz_de_categorias():
    gt_cat = np.array([[1, 1, 2, 2], [1, 1, 2, 2]])
    pred_cat = np.array([[1, 1, 1, 2], [1, 7, 2, 2]])
    assert cr.iou(gt_cat == 1, pred_cat == 1) == (3, 5)   # intersección, unión
    inst = np.array([[5, 5, 9, 9], [5, 5, 9, 9]])
    filas = cr.por_objeto(inst, {5: 1, 9: 2}, pred_cat, min_px=1)
    assert {(f["oid"], f["gt"], f["pred"]) for f in filas} == {(5, 1, 1), (9, 2, 2)}
    assert [f for f in filas if f["oid"] == 9][0]["acuerdo"] == 0.75
