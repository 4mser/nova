# depto: modo departamento estático

Fotos de un departamento vacío → poses de todas las fotos juntas → una grilla del piso por pieza → el grafo del
mundo del departamento. Las redes corren en Kaggle; en el PC solo hay geometría. Cómo sacar las fotos:
[`docs/captura_depto.md`](../docs/captura_depto.md).

| Fase | Módulo | Qué hace |
|---|---|---|
| 1 | `ingestar.py` | carpeta de fotos → `manifiesto.csv` (pieza, punto, foto de puerta, rumbo, cabeceo, lente) |
| 2 | `registrar.py`, `kaggle_registro.py`, `registro.py` | MapAnything en Kaggle (GPU T4) → poses en el marco común del piso, prueba de la ronda contra el giroscopio → `poses.json` |
| 3 | `unir.py` | grillas de cada foto + `poses.json` → una grilla con evidencia (log-odds), zonas de RCP y `planta.png` |
| 4 | `exportar.py` | la maqueta 3D de todas las fotos en el marco común: visor (`python visor.py`) y `nube_depto.ply` |

```
python -m depto.ingestar fotos/depto_AAAAMMDD --salida trabajo/depto/manifiesto.csv
python -m depto.registrar subir trabajo/depto/manifiesto.csv --nombre depto_AAAAMMDD
python -m depto.unir trabajo/depto/manifiesto.csv --nombre depto_AAAAMMDD
python -m depto.exportar trabajo/depto/manifiesto.csv --nombre depto_AAAAMMDD
```

## Modelos y licencias

Revisado en las fichas de Hugging Face el 26-11-2026. Antes de cualquier uso comercial hay que leer las fichas
marcadas «other».

| Modelo | Para qué | Licencia |
|---|---|---|
| `facebook/map-anything-apache` (código en el commit `3d10cf7` de facebookresearch/map-anything) | poses de todas las fotos juntas | Apache 2.0 |
| `Ruicheng/moge-2-vitl-normal` (microsoft/MoGe) | profundidad, normales e intrínsecos por foto | MIT |
| `facebook/mask2former-swin-large-ade-semantic` | segmentación ADE20K por foto | «other» en la ficha |
| `nvidia/segformer-b5-finetuned-ade-640-640` (respaldo si Mask2Former falla) | segmentación ADE20K por foto | «other» en la ficha (licencia de NVIDIA) |

El respaldo COLMAP que pide la tarea no está hecho: la ronda del 26-11 pasó con MapAnything en los tres modos y
no hizo falta. Si una captura no pasa, ese es el siguiente paso.
