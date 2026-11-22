# rcp-espacial

Prototipo: de una foto o un video del celular a un **estado del mundo** en 3D (piso, muebles, persona, peligros) y a la **zona donde conviene acostar a alguien para hacerle RCP**.

> Prototipo de investigación. No sirve para una emergencia real. Ante un paro cardíaco, llama al 131 y sigue al operador.

## Cómo se usa

| Quiero | Comando |
|---|---|
| Escanear una pieza con un video del teléfono conectado por cable | `python escanear.py` |
| Escanear con un video que ya está en el PC | `python escanear.py --video ruta.mp4` |
| Una sola foto | `python correr.py fotos/mi_foto.jpg` |
| Recalcular sin volver a Kaggle | `python escanear.py --solo-local resultados/escaneo_X` o `python correr.py --solo-geometria resultados/X` |
| Tests | `python -m pytest tests -q` |

Cada corrida deja en `resultados/<nombre>/` estos archivos:

- `resultado.html`: qué hacer, el mapa, las imágenes y el JSON.
- `vista_3d.html`: la nube de puntos interactiva.
- `estado_del_mundo.json`
- `nube.ply`, solo en el escaneo; se abre con CloudCompare o MeshLab.

### Cómo grabar el video

- Usa la cámara normal (1x) y graba entre 20 y 40 segundos.
- Camina despacio, con el celular a la altura del pecho y apuntando un poco hacia abajo.
- Haz un arco por la pieza, para que el piso, los muebles y la persona salgan desde varios ángulos.
- El piso que no aparece en el video queda como desconocido, nunca como libre.
- El teléfono tiene que estar desbloqueado y en modo **Transferir archivos**.

## Cómo funciona

```
video ─► 40 cuadros nítidos (PC, OpenCV)
      ─► dataset privado de Kaggle
      ─► kernel privado con GPU T4:
           VGGT-1B        poses de cámara + profundidad consistente entre cuadros
           MoGe-2         escala en metros (mediana de varios cuadros)
           Mask2Former    etiqueta ADE20K por píxel (piso, cama, persona, escalera…)
      ─► nube.npz
      ─► PC (numpy/scipy, sin redes):
           piso por RANSAC → marco con z hacia arriba → grilla de 5 cm libre/ocupado/desconocido/peligro
           → paciente (postura y sobre qué está) → zonas de 2,0 × 1,3 m (cuerpo + quien comprime)
           → instrucciones por reglas
```

La foto sola usa MoGe-2 y Mask2Former sobre una imagen. Las redes corren en Kaggle y no en el PC, porque el PC se sobrecalienta con redes neuronales.

| Archivo | Qué hace |
|---|---|
| `kaggle_modelos.py` | Kernel para una foto: MoGe-2 y Mask2Former |
| `kaggle_escaneo.py` | Kernel para el escaneo: VGGT, la escala de MoGe-2 y Mask2Former |
| `estado_mundo.py` | Geometría, reglas y dibujos para una foto (la reusa el escaneo) |
| `nube_estado.py` | Estado del mundo sobre la nube del escaneo |
| `correr.py` / `escanear.py` | Lanzadores (Kaggle CLI como `benjacampos`) |
| `traer_del_telefono.ps1` | Copia por cable (MTP) el último video o foto de `DCIM\Camera` |

## Límites conocidos

- La escala en metros viene de una estimación monocular (MoGe-2). El JSON trae la altura de la cámara como control: si no está entre 1 y 1,8 m, desconfía de las distancias.
- La inclinación del piso respecto a la gravedad no se puede medir sin IMU. Se asume que el piso es horizontal.
- La distancia a la zona es en línea recta, no un camino que esquive muebles.
- La postura del paciente sale de una regla simple de altura y largo. Una persona cortada por el borde de la foto o tapada puede salir mal.
- Faltan los signos vitales (presión, pulso). Siguiente etapa: monitor BLE (servicio 0x1810) por MQTT.

## Repos que usa

[microsoft/MoGe](https://github.com/microsoft/MoGe) (commit `b942f00`, MoGe-2) · [facebookresearch/vggt](https://github.com/facebookresearch/vggt) (commit `a288dd0`) · [Mask2Former ADE20K](https://huggingface.co/facebook/mask2former-swin-large-ade-semantic) vía transformers.
