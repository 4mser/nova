"""Reloj por tramos y trayectorias del video de la demo (orquestador/video_demo.py)."""
import math

import pytest

from orquestador import video_demo as vd


def _tl(t_llm, t_dea=19.6, fin=None):
    return {"t_dea": t_dea, "t_llm": t_llm, "fin": fin or t_llm + 10}


def test_tramos_cubren_el_reloj_sin_huecos_y_la_espera_dura_unos_20_s():
    tl = _tl(t_llm=300.0)
    tr = vd.tramos(tl)
    assert tr[0][0] == 0.0 and tr[-1][1] == tl["fin"]
    assert all(a[1] == b[0] for a, b in zip(tr, tr[1:]))
    assert tr[0][2] == 2.0 and tr[-1][2] == 1.0
    espera = tr[1]
    assert (espera[1] - espera[0]) / espera[2] == pytest.approx(20.0)


def test_si_el_llm_decide_rapido_no_hay_avance_rapido():
    tr = vd.tramos(_tl(t_llm=12.0, fin=40.0))
    assert [v for *_, v in tr] == [2.0, 1.0]
    assert tr[0] == (0.0, 12.0, 2.0)


def test_trayecto_mide_largo_y_rumbo():
    t = vd.Trayecto([(0, 0), (3, 0), (3, 4)], ventana=1)
    assert t.L == pytest.approx(7.0)
    assert t.en(5.0) == pytest.approx([3.0, 2.0])
    assert t.rumbo(1.0) == pytest.approx(0.0, abs=1e-6)
    assert t.rumbo(5.0) == pytest.approx(90.0, abs=1e-6)
    assert math.isclose(t.en(99)[1], 4.0)
    densa = vd.Trayecto([(0.05 * k, 0) for k in range(61)] + [(3, 0.05 * k) for k in range(1, 81)], ventana=1)
    assert densa.distancia_a((3.1, 1.0)) == pytest.approx(4.0)   # se ajusta al vértice más cercano (cada 5 cm)
