"""Donde sacar la siguiente foto. Version 0: la primera ronda, girar en el lugar.

Reglas (sin redes, todo en el PC):
- Cobertura de azimut: lo primero es cubrir los 360 grados alrededor del punto donde estas. Es la senal mejor
  respaldada para piezas ("Sharper Frames, Worse Rooms", 2026: la cobertura pesa mas que la nitidez).
- Traslape: cada foto nueva comparte ~30 % de su campo de vision con la anterior, para que se puedan unir
  ("When Wider Views Fail", 2026: sin traslape, las vistas anchas fallan al registrarse).
- Inclinacion: 25-40 grados hacia abajo. El 25-11, con 9 grados y parado junto a un escritorio, cuatro de cinco
  fotos vieron casi nada de piso (0,02-0,23 m2), que es justo lo que importa para la zona de RCP.

Los rumbos son grados en el marco del giroscopio del celular (relativo: cero donde se abrio la pagina), con la
derecha positiva. Moverse a otro punto (la ronda siguiente) llega cuando las fotos se unan con MapAnything.
"""
import numpy as np

TRASLAPE = 0.30
CABECEO = (25.0, 40.0)  # grados hacia abajo: con menos no entra el piso cercano, con mas se pierden los muros
CABECEO_META = 30.0     # la primera foto (el gran angular vertical ve ~106 grados de alto: el techo queda fuera)


def cubiertos(rumbos, fov):
    """Grados (bins de 1) que ya vio alguna foto."""
    centros = np.arange(360) + 0.5
    cub = np.zeros(360, bool)
    for r in rumbos:
        dif = np.abs((centros - r + 180) % 360 - 180)
        cub |= dif <= fov / 2
    return cub


def _giro(desde, hasta):
    return float((hasta - desde + 180) % 360 - 180)


def siguiente(rumbos, cabeceos, fov, lado=1):
    """Siguiente toma. lado = +1 gira a la derecha, -1 a la izquierda."""
    if not rumbos:
        return {"tipo": "primera", "cabeceo": CABECEO_META,
                "mensaje": "Saca la primera foto: parate en medio de la pieza, lejos de muebles y muros, y apunta "
                           f"unos {CABECEO_META:.0f} grados hacia abajo (la flecha te dice cuanto) para que entre el piso."}
    cub = cubiertos(rumbos, fov)
    if cub.all():
        return {"tipo": "vuelta_completa", "mensaje": f"Vuelta completa en este punto ({len(rumbos)} fotos). "
                "El paso siguiente, moverse a otro punto, llega cuando unamos las fotos con MapAnything."}
    r0 = rumbos[0]
    paso = 0
    while paso < 360 and cub[int(np.floor(r0 + lado * (paso + 0.5))) % 360]:
        paso += 1
    borde = r0 + lado * paso                        # donde termina lo visto, hacia ese lado
    rumbo = float((borde + lado * fov * (0.5 - TRASLAPE)) % 360)
    giro = _giro(rumbos[-1], rumbo)
    cabeceo = float(np.clip(cabeceos[0], *CABECEO))
    hacia = "derecha" if giro >= 0 else "izquierda"
    return {"tipo": "girar", "rumbo": rumbo, "cabeceo": cabeceo, "giro": giro,
            "mensaje": f"Gira {abs(giro):.0f} grados a la {hacia} en el mismo lugar (gira el cuerpo, con el celular "
                       f"frente a ti) y apunta {cabeceo:.0f} grados hacia abajo."}
