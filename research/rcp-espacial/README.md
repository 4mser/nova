<div align="center">

# CPR Spatial Model: the NOVA point cloud

**Research by Benjamín Campos ([@B3njjaman](https://github.com/B3njjaman)) · computer vision and orchestration**

![Python](https://img.shields.io/badge/Python-3-3776ab?style=for-the-badge&logo=python&logoColor=white)
![Kaggle](https://img.shields.io/badge/Kaggle-T4_GPU-20beff?style=for-the-badge&logo=kaggle&logoColor=white)
![Tests](https://img.shields.io/badge/tests-268_passing-2ea44f?style=for-the-badge)

</div>

Photos from a phone become a 3D model of the room: the floor, the furniture, the people and the hazards. That model
says where someone can be laid down for CPR, and an orchestrator uses it to guide the people around during a cardiac
arrest: who compresses, who brings the AED, who takes over. It is the "point cloud of NOVA" taken out of the ship and
into a home.

> Research prototype. Do not use it in a real emergency. In Chile, call 131 and follow the operator.

The code, comments and the full write-up are in Spanish. The report is
[`docs/diagrama/diagrama.tex`](docs/diagrama/diagrama.tex) (9 chapters, compiled with XeLaTeX) and the short paper is
[`docs/paper/paper.tex`](docs/paper/paper.tex).

## Status (27-11-2026)

| Part | State |
|---|---|
| One photo → world state | Works end to end: MoGe-2 (metric depth) and Mask2Former ADE20K (labels) on Kaggle, floor by RANSAC, 5 cm grid, 2.0 × 1.3 m CPR zones on the PC |
| Live guided scan | Works with a real phone: `en_vivo.py` serves a page to the phone, an arrow tells the user where to take the next photo, and each photo is processed as it arrives. The map is built from photos only, never from video frames |
| Apartment mode | Phases 1 to 6: photo ingest, poses with MapAnything, a log-odds floor grid from every photo, 3D model, objects, rooms, scene graph. `depto.validar` has never run on real tape measurements |
| Public data | Hypersim `ai_050_003` and HM3D-Sem `00861` in ground-truth mode. The house tree follows INHerit-SG: floor → room → area → object, plus CPR zones (29 areas, 461 objects, 15 zones) |
| Networks vs ground truth | On 172 HM3D renders: floor IoU 90.9 %. MoGe-2 gets the shape right (1.8 % after aligning scale) but not the metric scale (7.4 % median error, 25 % at p90), so the scale has to be anchored |
| People and alerts | A digital twin per person with vitals and position, a health monitor with NOVA's rules, and an alert generator in the style of ContextMatters (goals G0 to G3, roles by arrival time). No language model decides anything during the emergency |
| Orchestrator | Two layers: the fixed protocol in code, and Qwen on Kaggle around it. The check on its proposals was measured on 300 random arrests: v1 catches 43.8 % of bad proposals, v2 92.8 %, v3 100 % by construction (closed list of actions per role) |
| Not done | Qwen with the v3 format is not measured yet; QLoRA is designed, not trained; floor gravity prior inside RANSAC |

## How it works

```
phone (Chrome page, gyroscope + camera) ──► en_vivo.py on the PC (port 8766)
   ──► Kaggle kernel: MoGe-2 + Mask2Former (MapAnything for the poses of a whole round)
   ──► PC, numpy/scipy only: floor by RANSAC → grid free/occupied/unknown/hazard
       → patient footprint → CPR zones → objects, rooms, graph → tree of the house
   ──► protocol (aviso.py) + orchestrator (orquestador/) ──► instructions per role
```

Neural networks never run on the PC: every model runs in private Kaggle kernels.

| Path | What it holds |
|---|---|
| `estado_mundo.py`, `nube_estado.py` | Geometry and rules for one photo and for a point cloud |
| `en_vivo.py`, `guiado.py`, `planificador.py`, `mapa_vivo.py` | Live guided scan: phone page, next-photo planner, live map |
| `personas.py`, `aviso.py`, `caminos.py` | Person twins, alert generator, walking paths over the floor |
| `kaggle_*.py`, `correr.py`, `escanear.py` | Kaggle kernels and launchers (the first version, 21-11, scanned from video) |
| `depto/` | Apartment mode: ingest, registration, log-odds grid, objects, rooms, graph, tree, validation |
| `publico/` | Hypersim and HM3D in ground-truth mode, renders, networks vs ground truth |
| `orquestador/` | Question bank over the graph, Qwen baseline, demo, live graph, proposal check and evaluator |
| `experimentos/` | Inpainting test (removing the person before MoGe-2) |
| `visor/`, `visor.py` | three.js viewer for the 3D model and the graph |
| `docs/` | Full report, short report, paper, design notes and the review rounds with Codex |

## Run it

```bash
# from the repo root
pip install -r research/rcp-espacial/requirements.txt
python -m pytest research/rcp-espacial -q        # 268 tests, CPU only, ~35 s, no data needed
                                                 # (2 of them need torch and are skipped without it)
```

From `research/rcp-espacial/`:

| I want to | Command |
|---|---|
| Live guided scan with the phone | `python en_vivo.py --sin-abrir` (add `--retomar` to resume a round) |
| One photo | `python correr.py fotos/my_photo.jpg` |
| HM3D house tree (needs the scene in `trabajo/hm3d/escena/`) | `python -m publico.hm3d verdad 00861-GLAQ4DNUx5U` |
| Orchestrator check on 300 arrests (needs the HM3D house) | `python -m orquestador.evaluador` |

The Kaggle launchers push private kernels and datasets under the `benjacampos` account (`USUARIO` in `correr.py` and
the `DATASET` constants). To run them with another account, change those names. GPU kernels use a T4
(`--accelerator NvidiaTeslaT4`).

## What is not in the repo

- `fotos/`, `videos/`, `resultados/` and `trabajo/`: photos of a real home, so they stay local. The figures made from
  them (`docs/diagrama/gen/*.png`, `*.jpg`) are rebuilt with the `gen_*.py` scripts.
- HM3D scenes and renders. The Matterport academic license does not allow redistributing them: request access and put
  the scene in `trabajo/`. The paper figures made from it (`docs/paper/fig/t_*`) are rebuilt with `docs/paper/figuras.py`.

## History

This work started as a standalone repository on 21-11-2026 and was moved here into `research/rcp-espacial/` with its
history, so `git log -- research/rcp-espacial` shows every step and fix. The first 8 commits (21-11 to 26-11) were
made as the work went. The work from 26-11 (night) and 27-11 was still uncommitted when it moved; it was committed on
03-12 in 10 commits split by topic, each dated with the time its files were last changed.

## Models it uses

[microsoft/MoGe](https://github.com/microsoft/MoGe) (MoGe-2) · [facebookresearch/vggt](https://github.com/facebookresearch/vggt) ·
[Mask2Former ADE20K](https://huggingface.co/facebook/mask2former-swin-large-ade-semantic) through transformers ·
[facebookresearch/map-anything](https://github.com/facebookresearch/map-anything) · Qwen through llama.cpp.
