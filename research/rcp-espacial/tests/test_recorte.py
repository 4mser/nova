"""Recorte de personas antes de MoGe-2 (kaggle_modelos.recortar_personas). Solo numpy: no corre redes."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kaggle_modelos as km  # noqa: E402

ETIQ = {0: "wall", 3: "floor", 12: "person", 19: "chair"}


def foto():
    rng = np.random.default_rng(0)
    return rng.integers(0, 255, (120, 90, 3), dtype=np.uint8)


def test_rellena_la_persona_agrandada_y_no_toca_el_resto():
    img = foto()
    original = img.copy()
    seg = np.full((120, 90), 3, np.int16)
    seg[40:80, 30:50] = 12
    out, masc = km.recortar_personas(img, seg, ETIQ)
    assert (img == original).all(), "la foto original no se modifica"
    assert masc[40:80, 30:50].all()
    assert masc[40 - km.MARGEN_PERSONA[0], 40] and not masc[40 - km.MARGEN_PERSONA[0] - 1, 40]   # 8 px arriba
    assert masc[60, 30 - km.MARGEN_PERSONA[1]] and not masc[60, 30 - km.MARGEN_PERSONA[1] - 1]   # 6 px al lado
    assert (out[masc] == km.GRIS).all()
    assert (out[~masc] == img[~masc]).all()


def test_sin_personas_la_foto_queda_igual():
    img = foto()
    seg = np.full((120, 90), 3, np.int16)
    out, masc = km.recortar_personas(img, seg, ETIQ)
    assert not masc.any() and (out == img).all()


def test_si_la_segmentacion_fallo_no_se_recorta():
    img = foto()
    out, masc = km.recortar_personas(img, None, {})
    assert masc is None and (out == img).all()


def test_etiqueta_con_comas_tambien_es_persona():
    img = foto()
    seg = np.full((120, 90), 3, np.int16)
    seg[40:80, 30:50] = 12
    out, masc = km.recortar_personas(img, seg, {3: "floor", 12: "person, individual, someone"})
    assert masc[40:80, 30:50].all() and (out[masc] == km.GRIS).all()


def test_no_confunde_clases_que_solo_empiezan_con_person():
    img = foto()
    seg = np.full((120, 90), 3, np.int16)
    seg[40:80, 30:50] = 12
    _, masc = km.recortar_personas(img, seg, {3: "floor", 12: "personal computer"})
    assert not masc.any()
