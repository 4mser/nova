"""Modo con redes sobre los renders de HM3D: MoGe-2 + Mask2Former ADE20K por foto, en Kaggle (T4), nunca en el PC.

    python -m publico.kaggle_hm3d subir 00861        # dataset privado + kernel + espera + baja
    python -m publico.kaggle_hm3d bajar 00861        # solo bajar la salida

Benja aceptó la licencia académica de Matterport (26-11) para subir los renders a un dataset PRIVADO.
El kernel se arma con el código de kaggle_multivista.py (mismo commit y pesos de MoGe-2 y el mismo Mask2Former del
núcleo), sin MapAnything: las poses de los renders son conocidas. Por foto guarda lo mínimo para el núcleo: z de MoGe-2
(float16), valido, intrínsecos normalizados y etiquetas ADE20K; los puntos se rehacen con z y K.
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

DATASET = "benjacampos/rcp-espacial-hm3d-renders"
SLUG = "rcp-espacial-hm3d-seg"

MAIN_HM3D = '''

def main_hm3d():
    import numpy as np
    info["python"] = sys.version.split()[0]
    info["versiones_antes"] = versiones()
    imgs = cargar_cuadros()
    log("fotos", len(imgs), imgs[0].size)
    with cronometro("moge_instalar_y_pesos"):
        modelo, dev = preparar_moge()
    with cronometro("seg_pesos"):
        seg = preparar_segmentador()
    info["segmentador"] = seg["nombre"] if seg else None
    json.dump(seg["etiquetas"] if seg else {}, open(f"{SALIDA}/nombres_clases.json", "w"))
    for i, im in enumerate(imgs):
        with cronometro(f"foto_{i}"):
            geo = correr_moge(modelo, dev, im, FOV_X[0])
            lab = segmentar(seg, im) if seg else np.full((im.height, im.width), -1, np.int16)
        np.savez_compressed(f"{SALIDA}/vista_{i:03d}.npz", z=geo["points"][..., 2].astype(np.float16),
                            valido=geo["mask"].astype(bool), intrinsecos=geo["intrinsics"].astype(np.float32),
                            etiquetas=lab.astype(np.int16))
        if i % 20 == 0:
            log("van", i + 1, "de", len(imgs))
            guardar_info()
    guardar_info()
    log("LISTO", len(imgs))
'''


def generar_script(fov):
    codigo = (RAIZ / "kaggle_multivista.py").read_text(encoding="utf-8")
    codigo = codigo.replace("FOV_X = None  # @@FOV@@", f"FOV_X = [{fov!r}]  # @@FOV@@", 1)
    codigo = codigo.replace('NOMBRE = "multivista"  # @@NOMBRE@@', 'NOMBRE = "hm3d_seg"  # @@NOMBRE@@', 1)
    fin = 'if __name__ == "__main__":\n    main()'
    assert codigo.rstrip().endswith(fin)
    return codigo.rstrip()[: -len(fin)] + MAIN_HM3D + '\n\nif __name__ == "__main__":\n    main_hm3d()\n'


def preparar_dataset(fotos, destino):
    destino = Path(destino)
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    indice = json.loads((fotos / "indice.json").read_text(encoding="utf-8"))
    nombres = []
    for k, f in enumerate(indice):
        shutil.copy(fotos / f["foto"] / "foto.jpg", destino / f"vista_{k:03d}.jpg")
        nombres.append(f["foto"])
    (destino / "vistas.json").write_text(json.dumps(nombres), encoding="utf-8")
    (destino / "dataset-metadata.json").write_text(json.dumps(
        {"title": DATASET.split("/")[1], "id": DATASET, "licenses": [{"name": "other"}],
         "description": "Renders privados de HM3D (Matterport, licencia académica no comercial). No redistribuir."}),
        encoding="utf-8")
    return nombres


def subir(escena):
    import correr
    import multivista
    from publico import hm3d_fotos
    fotos = RAIZ / "trabajo" / "hm3d" / f"{escena}_fotos"
    d_ds = RAIZ / "trabajo" / "hm3d" / "dataset_kaggle"
    nombres = preparar_dataset(fotos, d_ds)
    print(len(nombres), "fotos al dataset privado", DATASET)
    st = multivista.kaggle("datasets", "status", DATASET)
    if st.returncode == 0 and "ready" in (st.stdout + st.stderr).lower():
        r = multivista.kaggle("datasets", "version", "-p", str(d_ds), "-m", f"renders {escena}", "-r", "skip")
    else:
        r = multivista.kaggle("datasets", "create", "-p", str(d_ds), "-r", "skip")
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el dataset")
    t0 = time.time()
    time.sleep(15)
    while "ready" not in (multivista.kaggle("datasets", "status", DATASET).stdout or "").lower():
        if time.time() - t0 > 900:
            sys.exit("el dataset no quedó listo en 15 min")
        time.sleep(15)
    print(f"dataset listo en {time.time() - t0:.0f} s")
    d_k = RAIZ / "trabajo" / "hm3d" / "kernel_kaggle"
    d_k.mkdir(parents=True, exist_ok=True)
    (d_k / "hm3d_seg.py").write_text(generar_script(hm3d_fotos.FOV_X), encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="hm3d_seg.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[DATASET], competition_sources=[], kernel_sources=[], model_sources=[])
    (d_k / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    r = multivista.kaggle("kernels", "push", "-p", str(d_k), "--accelerator", "NvidiaTeslaT4")
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    ok = correr.esperar(max_min=150, slug=SLUG)
    destino = bajar(escena)
    if not ok:
        correr.mostrar_log(destino)
        sys.exit("FALLÓ o se acabó el tiempo")
    return destino


def bajar(escena):
    import correr
    destino = correr.bajar(f"hm3d_{escena}_redes", slug=SLUG)
    vistas = json.loads((RAIZ / "trabajo" / "hm3d" / "dataset_kaggle" / "vistas.json").read_text(encoding="utf-8"))
    (destino / "vistas.json").write_text(json.dumps(vistas), encoding="utf-8")
    print("bajado en", destino, len(list(destino.glob("vista_*.npz"))), "fotos")
    return destino


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # las barras de progreso de kaggle no son cp1252
    ap = argparse.ArgumentParser(prog="python -m publico.kaggle_hm3d")
    ap.add_argument("accion", choices=["subir", "bajar"])
    ap.add_argument("escena", default="00861")
    a = ap.parse_args(argv)
    (subir if a.accion == "subir" else bajar)(a.escena)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
