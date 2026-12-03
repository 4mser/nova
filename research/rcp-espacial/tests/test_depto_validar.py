"""Fase 5: validación contra la huincha (YAML) y contra la verdad de terreno (depto/validar.py)."""
import numpy as np

from depto import validar as va


def camaras():
    # punto A en (0, 0) a 1,40 m; B en (0,8, 0) a 1,42 m; C en (0, 0,9) a 1,38 m (dos fotos por punto)
    return [{"pieza": "cocina", "punto": "A", "x": 0.0, "y": 0.0, "altura": 1.40},
            {"pieza": "cocina", "punto": "A", "x": 0.02, "y": 0.0, "altura": 1.40},
            {"pieza": "cocina", "punto": "B", "x": 0.80, "y": 0.0, "altura": 1.42},
            {"pieza": "cocina", "punto": "C", "x": 0.0, "y": 0.90, "altura": 1.38}]


def test_medidas_de_huincha_y_escala():
    medidas = [{"tipo": "altura_camara", "pieza": "cocina", "punto": "A", "valor_m": 1.40},
               {"tipo": "distancia_puntos", "pieza": "cocina", "a": "A", "b": "B", "valor_m": 0.80},
               {"tipo": "distancia_puntos", "pieza": "cocina", "a": "A", "b": "C", "valor_m": 0.90}]
    r = va.contra_huincha(medidas, camaras())
    assert [round(m["modelo_m"], 2) for m in r["medidas"]] == [1.40, 0.79, 0.90]
    assert abs(r["error_escala"]) < 0.03 and r["escala_ok"]
    medidas[1]["valor_m"] = 0.70                          # la huincha dice 0,70: el modelo queda 13 % largo
    medidas[2]["valor_m"] = 0.80
    r = va.contra_huincha(medidas, camaras())
    assert not r["escala_ok"]


def test_huella_de_una_caja_girada():
    # caja de 1,0 × 0,5 m girada 90° en z: en planta queda de 0,5 × 1,0
    R = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    poli = va.huella_caja(np.array([2.0, 3.0, 0.4]), np.array([1.0, 0.5, 0.8]), R)
    xs, ys = poli[:, 0], poli[:, 1]
    assert np.isclose(xs.max() - xs.min(), 0.5) and np.isclose(ys.max() - ys.min(), 1.0)


def test_zona_sobre_un_mueble_se_detecta():
    zona = {"id": "z1", "esquinas": [[0, 0], [2, 0], [2, 1.3], [0, 1.3]]}
    mueble = np.array([[1.5, 1.0], [2.5, 1.0], [2.5, 2.0], [1.5, 2.0]])
    lejos = mueble + 5
    assert va.zona_choca(zona, mueble) > 0
    assert va.zona_choca(zona, lejos) == 0
