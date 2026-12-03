"""Reconstruccion v2 en Modal (las redes corren alla, nunca en el PC). El algoritmo esta en reconstruccion_v2.py.

Modal pide un medio de pago registrado para usar cualquier GPU (incluso L4).
Prueba de humo (sin GPU): ver humo().
"""
import io
import time

import modal

VGGT_REPO, VGGT_COMMIT = "https://github.com/facebookresearch/vggt.git", "a288dd0f14786c93483e45524328726ab7b1b4ce"
MOGE_REPO, MOGE_COMMIT = "https://github.com/microsoft/MoGe.git", "b942f00bdc2a2a23ebb474fbe034d487e6dcceec"
UTILS3D = "git+https://github.com/EasternJournalist/utils3d.git@3fab839f0be9931dac7c8488eb0e1600c236e183"
GPU = "L4"   # 24 GB: hasta ~120 cuadros clave a 518 px

imagen = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "libgl1", "libglib2.0-0")
    .pip_install("torch==2.5.1", "torchvision==0.20.1", index_url="https://download.pytorch.org/whl/cu124")
    .pip_install("numpy<2.2", "pillow", "huggingface_hub", "safetensors", "einops", "opencv-python-headless",
                 "scipy", "transformers==4.46.3", "trimesh", "click", "plyfile")
    .run_commands(f"git clone -q {VGGT_REPO} /opt/vggt && git -C /opt/vggt checkout -q {VGGT_COMMIT}",
                  f"git clone -q {MOGE_REPO} /opt/MoGe && git -C /opt/MoGe checkout -q {MOGE_COMMIT}",
                  f"pip install -q --no-deps '{UTILS3D}'")
    .env({"HF_HOME": "/cache/hf", "PYTHONPATH": "/opt/vggt:/opt/MoGe"})
    .add_local_python_source("reconstruccion_v2")
)
pesos = modal.Volume.from_name("rcp-espacial-pesos", create_if_missing=True)
app = modal.App("rcp-espacial", image=imagen)


@app.function(gpu=GPU, timeout=40 * 60, volumes={"/cache": pesos}, memory=32768)
def reconstruir(jpgs: list, nombre: str) -> dict:
    from PIL import Image
    import reconstruccion_v2 as r2
    t0 = time.time()
    imgs = [Image.open(io.BytesIO(b)).convert("RGB") for b in jpgs]
    npz, info = r2.reconstruir_cuadros(imgs, nombre, log=lambda *a: print(f"[{time.time() - t0:6.1f}s]", *a, flush=True))
    pesos.commit()
    return {"npz": npz, "info": info}


@app.function(timeout=600)
def humo() -> str:
    """Comprueba la imagen sin GPU: que importen VGGT, MoGe-2, transformers y el algoritmo."""
    import torch
    from moge.model.v2 import MoGeModel  # noqa: F401
    from transformers import Mask2FormerForUniversalSegmentation  # noqa: F401
    from vggt.models.vggt import VGGT  # noqa: F401
    import reconstruccion_v2  # noqa: F401
    return "imagen ok: torch " + torch.__version__


def reconstruir_remoto(jpgs, nombre):
    """Lanza la app efimera, corre la reconstruccion y devuelve {'npz': bytes, 'info': dict}."""
    with modal.enable_output(), app.run():
        return reconstruir.remote(jpgs, nombre)
