# Captura del departamento (modo estático)

Guía para fotografiar un departamento vacío y armar después un solo grafo del mundo (`depto/`). No es en
tiempo real: primero se sacan todas las fotos y después se procesan. Solo fotos, nunca video.

## Antes de empezar

- **El departamento vacío y quieto.** Que no aparezca ninguna persona ni mascota, y que no se mueva nada
  (puertas, sillas, cortinas) mientras se fotografía una pieza.
- **Luz:** prende las luces o abre las cortinas. Si la cámara activa el modo noche, falta luz.
- **Un solo lente.** Usa la página del celular (`python en_vivo.py --depto`), que guarda el rumbo y la
  inclinación de cada foto. Saca todas las fotos con el mismo lente: no cambies entre el gran angular y el
  normal. `depto.ingestar` avisa si se mezclaron.
- **Cinta de papel y huincha.** La cinta sirve para marcar los puntos en el piso; las medidas de la huincha
  van en el YAML de validación (ver más abajo).
- **La caja de prueba:** una caja con sus medidas anotadas.

## En cada pieza

1. **Punto A.** Márcalo con cinta lejos de los muebles, donde se vea la mayor parte de la pieza. Anota en la
   página la pieza (por ejemplo `cocina`) y el punto (`A`).
2. **La ronda desde A:** 12 fotos girando el cuerpo 30° cada vez, sin mover los pies, y una foto 13 que
   repite la primera para medir el cierre. Inclina el celular 25 a 35° hacia abajo, de modo que el piso ocupe
   cerca de un tercio de la foto. Con el gran angular de 89,9°, girar 30° deja un traslape de 67 %, más que
   el 45–50 % mínimo. Así que conviene, porque más traslape ayuda a registrar.
3. **Puntos B y C**, a 0,6–1,0 m de A, marcados con cinta. Desde cada uno, 3 fotos que compartan cerca de dos
   tercios de lo que ven con alguna foto de la ronda, con las patas de los muebles a la vista. Es la
   traslación que la ronda no tiene. **Al menos una foto desde B y una desde C tienen que mostrar la cinta de
   A:** la ronda nunca ve el piso bajo tus pies, y en la cocina del 26-11 ese hueco de 0,73 m² fue justo lo que
   impidió encontrar una zona de RCP de 2,0 × 1,3 m.
4. **Huincha:** la altura del celular en A, B y C; las distancias A–B, A–C y B–C; el largo de las paredes de
   la pieza (entre esquinas); y la distancia de los muebles grandes a la pared más cercana.

## En cada puerta

- **3 o 4 fotos de puerta**, marcadas con el botón «foto de puerta» de la página. Sácalas desde el umbral,
  corriéndote un poco hacia el lado entre una y otra. Que en cada foto se vean las dos piezas y detalles
  fijos de las dos: el marco, un enchufe, una esquina.
- **Desde los dos lados:** saca al menos una de esas fotos desde cada lado del umbral. Una conexión
  `conecta_con` entre piezas necesita fotos de los dos lados y paso libre observado; la etiqueta «puerta» de
  la segmentación sola no basta.

## La prueba de la zona de RCP

- Marca en el piso con cinta un rectángulo de 2,00 × 1,30 m en una parte libre; para que quede cuadrado,
  sus dos diagonales deben medir 2,385 m. Adentro marca uno de 1,80 × 1,10 m.
- Saca 2 fotos con la caja de prueba dentro del rectángulo. Ninguna zona de RCP puede caer sobre la caja ni
  sobre un mueble medido.

## Después

```
python -m depto.ingestar fotos/depto_AAAAMMDD --salida trabajo/depto/manifiesto.csv
python -m depto.registrar subir trabajo/depto/manifiesto.csv --nombre depto_AAAAMMDD
```

`depto.ingestar` arma el manifiesto (foto, pieza, punto, foto de puerta, rumbo, cabeceo) y avisa lo que falta:
fotos sin pieza, piezas sin foto de puerta y lentes mezclados. El manifiesto se puede corregir a mano.
