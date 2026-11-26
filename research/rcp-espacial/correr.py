"""Foto -> estado del mundo. Las redes corren en Kaggle (privado, GPU T4); la geometria, en el PC.

    python correr.py fotos/mi_foto.jpg          # todo: sube, espera, baja, calcula y abre el resultado
    python correr.py --ejemplo                   # prueba con una foto de ejemplo de MoGe
    python correr.py --solo-geometria resultados/mi_foto   # recalcula en el PC sin volver a Kaggle

La foto se normaliza aqui (orientacion, 1024 px, sin EXIF ni GPS) y viaja embebida en el script de un
kernel privado de Kaggle: no pasa por GitHub ni por un dataset publico.
"""
import argparse
import base64
import io
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
USUARIO = "benjacampos"
SLUG = "rcp-espacial-modelos"
LADO_MAX = 1024


def avisar(msg):
    """Estado de la corrida para el visor en vivo (visor.py lo sirve en /api/estado)."""
    (RAIZ / "trabajo").mkdir(exist_ok=True)
    (RAIZ / "trabajo" / "pipeline.json").write_text(json.dumps({"msg": msg, "t": time.time()}, ensure_ascii=False),
                                                     encoding="utf-8")
    print("[estado]", msg, flush=True)


def kaggle(*args, check=True):
    return subprocess.run([sys.executable, "-m", "kaggle.cli", *args], capture_output=True, text=True, check=check)


def fov_desde_exif(img):
    """Campo de vision horizontal desde la focal equivalente a 35 mm (diagonal 43,27 mm), si viene en el EXIF."""
    try:
        exif = img.getexif()
        f35 = exif.get_ifd(0x8769).get(0xA405) or exif.get(0xA405)
        if not f35:
            return None
        from PIL import ImageOps
        w, h = ImageOps.exif_transpose(img).size
        ancho_eq = 43.27 * w / math.hypot(w, h)
        return round(math.degrees(2 * math.atan(ancho_eq / 2 / float(f35))), 2)
    except Exception:
        return None


def preparar_foto(ruta, nombre):
    from PIL import Image, ImageOps
    img = Image.open(ruta)
    fov = fov_desde_exif(img)
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > LADO_MAX:
        f = LADO_MAX / max(img.size)
        img = img.resize((round(img.width * f), round(img.height * f)), Image.LANCZOS)
    destino = RAIZ / "trabajo" / nombre
    destino.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)  # sin exif: se va el GPS
    (destino / "foto.jpg").write_bytes(buf.getvalue())
    return buf.getvalue(), fov, img.size


def generar_kernel(foto_bytes, fov, nombre):
    codigo = (RAIZ / "kaggle_modelos.py").read_text(encoding="utf-8")
    b64 = base64.b64encode(foto_bytes).decode() if foto_bytes else None
    codigo = re.sub(r"^FOTO_B64 = .*$", f"FOTO_B64 = {b64!r}", codigo, count=1, flags=re.M)
    codigo = re.sub(r"^FOV_X = .*$", f"FOV_X = {fov!r}", codigo, count=1, flags=re.M)
    codigo = re.sub(r"^NOMBRE = .*$", f"NOMBRE = {nombre!r}", codigo, count=1, flags=re.M)
    d = RAIZ / "trabajo" / "kernel"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kaggle_modelos.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{USUARIO}/{SLUG}", title=SLUG, code_file="kaggle_modelos.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[], competition_sources=[], kernel_sources=[], model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return d


def subir(d):
    r = kaggle("kernels", "push", "-p", str(d), "--accelerator", "NvidiaTeslaT4", check=False)
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")


def esperar(max_min=25, slug=SLUG):
    t0 = time.time()
    ultimo = ""
    time.sleep(20)
    while time.time() - t0 < max_min * 60:
        r = kaggle("kernels", "status", f"{USUARIO}/{slug}", check=False)
        s = (r.stdout + r.stderr).strip()
        estado = s.lower()
        if estado != ultimo:
            print(f"[{time.time() - t0:5.0f}s] {s}", flush=True)
            ultimo = estado
        if "kernelworkerstatus.complete" in estado:
            return True
        # solo el estado del kernel cuenta: un error pasajero de la API (429, red) no es un kernel fallido
        if "kernelworkerstatus.error" in estado or "kernelworkerstatus.cancel" in estado:
            return False
        time.sleep(15)
    return False


def bajar(nombre, slug=SLUG):
    destino = RAIZ / "resultados" / nombre
    destino.mkdir(parents=True, exist_ok=True)
    kaggle("kernels", "output", f"{USUARIO}/{slug}", "-p", str(destino), "-o", check=False)
    return destino


def mostrar_log(destino):
    for f in destino.glob("*.log"):
        texto = f.read_text(encoding="utf-8", errors="replace")
        try:  # el log de Kaggle es una lista JSON de {stream_name, data}
            texto = "".join(e.get("data", "") for e in json.loads(texto))
        except Exception:
            pass
        print(texto[-4000:])


def geometria(destino):
    sys.path.insert(0, str(RAIZ))
    import estado_mundo
    html = estado_mundo.procesar(destino)
    print("resultado:", html)
    if os.name == "nt" and not os.environ.get("RCP_SIN_ABRIR"):
        os.startfile(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("foto", nargs="?")
    ap.add_argument("--ejemplo", action="store_true")
    ap.add_argument("--solo-geometria", metavar="CARPETA")
    ap.add_argument("--sin-abrir", action="store_true")
    a = ap.parse_args()
    if a.solo_geometria:
        geometria(Path(a.solo_geometria).resolve())
        return
    if a.ejemplo:
        nombre, foto, fov = "ejemplo", None, None
    elif a.foto:
        nombre = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(a.foto).stem)[:40]
        foto, fov, tam = preparar_foto(a.foto, nombre)
        print(f"foto {tam[0]}x{tam[1]}, {len(foto) // 1024} KB, fov EXIF: {fov}")
    else:
        sys.exit("pasa una foto o --ejemplo")
    avisar(f"{nombre}: corriendo MoGe-2 y Mask2Former en Kaggle")
    subir(generar_kernel(foto, fov, nombre))
    ok = esperar()
    destino = bajar(nombre)
    if not ok or not (destino / "mapas.npz").exists():
        mostrar_log(destino)
        sys.exit("el kernel fallo; arriba esta el final del log")
    if a.sin_abrir:
        os.environ["RCP_SIN_ABRIR"] = "1"
    avisar(f"{nombre}: calculando el estado del mundo")
    geometria(destino)
    avisar(f"{nombre}: listo")


if __name__ == "__main__":
    main()
