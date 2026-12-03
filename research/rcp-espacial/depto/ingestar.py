"""Fase 1 del modo departamento: una carpeta de fotos ya sacadas -> manifiesto.csv por pieza.

    python -m depto.ingestar <carpeta_fotos>                      # escribe <carpeta>/manifiesto.csv
    python -m depto.ingestar fotos --sesion ihckq6s2 --pieza cocina --punto A --salida trabajo/depto/manifiesto.csv

De dónde sale cada columna (de lo más a lo menos específico):
- pieza: el JSON del celular (campo "pieza") > --pieza > la subcarpeta donde está la foto > vacío.
- punto: el JSON ("punto") > --punto > vacío. es_puerta: el JSON ("puerta" o "es_puerta").
- rumbo, cabeceo, fov_x, sesion: solo del JSON que guarda en_vivo.py al lado de cada foto. Sin JSON quedan vacíos
  y el registro (fase 2) sale solo de las imágenes.
- focal35: el JSON o el EXIF (FocalLengthIn35mmFilm). Sirve para avisar si se mezclaron lentes.
No copia ni mueve fotos: el manifiesto apunta a ellas con su ruta relativa al propio manifiesto, así sirve aunque
viva en otra carpeta. Se puede corregir a mano (por eso no se pisa sin --forzar). leer() lo carga de vuelta.
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

COLUMNAS = ["foto", "pieza", "punto", "es_puerta", "rumbo", "cabeceo", "fov_x", "focal35", "sesion", "ancho",
            "alto", "origen"]
EXTENSIONES = {".jpg", ".jpeg", ".png"}
EXIF_IFD, FOCAL35, ORIENTACION = 0x8769, 0xA405, 274


def _num(x):
    try:
        return None if x is None or x == "" else float(x) if not float(x).is_integer() else int(float(x))
    except (TypeError, ValueError):
        return None


def _exif(ruta):
    """(focal35, ancho, alto) con el giro del EXIF aplicado al tamaño."""
    with Image.open(ruta) as im:
        ancho, alto = im.size
        exif = im.getexif()
        if exif.get(ORIENTACION) in (5, 6, 7, 8):
            ancho, alto = alto, ancho
        focal = exif.get_ifd(EXIF_IFD).get(FOCAL35)
    return _num(focal), ancho, alto


def _json_al_lado(ruta):
    lado = ruta.with_suffix(".json")
    if not lado.exists():
        return None
    try:
        d = json.loads(lado.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def armar(carpeta, sesion=None, pieza=None, punto=None):
    """Una fila por foto de la carpeta (recursivo), ordenadas por ruta."""
    carpeta = Path(carpeta)
    fotos = sorted((p for p in carpeta.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONES),
                   key=lambda p: p.relative_to(carpeta).as_posix())
    filas = []
    for ruta in fotos:
        rel = ruta.relative_to(carpeta)
        d = _json_al_lado(ruta)
        if sesion is not None and (d or {}).get("sesion") != sesion:
            continue
        focal, ancho, alto = _exif(ruta)
        d = d or {}
        carpeta_pieza = rel.parts[0] if len(rel.parts) > 1 else ""
        filas.append({
            "foto": rel.as_posix(),
            "pieza": d.get("pieza") or pieza or carpeta_pieza or "",
            "punto": d.get("punto") or punto or "",
            "es_puerta": bool(d.get("puerta") or d.get("es_puerta")),
            "rumbo": _num(d.get("rumbo")),
            "cabeceo": _num(d.get("cabeceo")),
            "fov_x": _num(d.get("fov_x")),
            "focal35": _num(d.get("focal35")) if d.get("focal35") is not None else focal,
            "sesion": d.get("sesion") or "",
            "ancho": _num(d.get("ancho")) or ancho,
            "alto": _num(d.get("alto")) or alto,
            "origen": "json" if d else "exif",
        })
    return filas


def revisar(filas):
    """Avisos antes de registrar: lentes mezclados, fotos sin pieza, piezas sin foto de puerta."""
    avisos = []
    if not filas:
        return ["no hay fotos"]
    lentes = Counter(f["focal35"] for f in filas if f["focal35"] is not None)
    if len(lentes) > 1:
        avisos.append("hay fotos de lentes distintos (focal 35 mm: "
                      + ", ".join(f"{k} mm x{n}" for k, n in sorted(lentes.items())) + "): usa un solo lente")
    sin_pieza = [f["foto"] for f in filas if not f["pieza"]]
    if sin_pieza:
        avisos.append(f"{len(sin_pieza)} fotos sin pieza (ponla en el manifiesto o usa subcarpetas): "
                      + ", ".join(sin_pieza[:5]) + (" ..." if len(sin_pieza) > 5 else ""))
    sin_orientacion = sum(f["rumbo"] is None for f in filas)
    if sin_orientacion:
        avisos.append(f"{sin_orientacion} fotos sin rumbo ni cabeceo del celular: su pose sale solo de las imágenes")
    piezas = {f["pieza"] for f in filas if f["pieza"]}
    if len(piezas) > 1:
        con_puerta = {f["pieza"] for f in filas if f["es_puerta"] and f["pieza"]}
        for p in sorted(piezas - con_puerta):
            avisos.append(f"la pieza «{p}» no tiene fotos de puerta: no se podrá amarrar con las demás")
    return avisos


def resumen(filas):
    por_pieza = defaultdict(lambda: Counter())
    for f in filas:
        por_pieza[f["pieza"] or "(sin pieza)"][f["punto"] or "?"] += 1
    lineas = [f"{len(filas)} fotos en {len(por_pieza)} piezas"]
    for p, puntos in sorted(por_pieza.items()):
        puertas = sum(1 for f in filas if (f["pieza"] or "(sin pieza)") == p and f["es_puerta"])
        lineas.append(f"  {p}: " + ", ".join(f"punto {k} x{n}" for k, n in sorted(puntos.items()))
                      + (f", {puertas} de puerta" if puertas else ""))
    return lineas


def _celda(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v)


def escribir(filas, salida, forzar=False, carpeta=None):
    """`carpeta`: donde están las fotos (las rutas de `filas` son relativas a ella). Se guardan relativas al manifiesto."""
    salida = Path(salida)
    if salida.exists() and not forzar:
        raise FileExistsError(f"{salida} ya existe (puede estar corregido a mano): usa --forzar para pisarlo")
    salida.parent.mkdir(parents=True, exist_ok=True)
    with open(salida, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS)
        w.writeheader()
        for fila in filas:
            fila = dict(fila)
            if carpeta is not None:
                fila["foto"] = Path(os.path.relpath(Path(carpeta) / fila["foto"], salida.parent)).as_posix()
            w.writerow({k: _celda(fila[k]) for k in COLUMNAS})
    return salida


def leer(manifiesto):
    """Filas del manifiesto con los tipos de vuelta y `ruta`, la ruta absoluta de cada foto."""
    manifiesto = Path(manifiesto)
    filas = []
    with open(manifiesto, encoding="utf-8", newline="") as f:
        for fila in csv.DictReader(f):
            for k in ("rumbo", "cabeceo", "fov_x", "focal35", "ancho", "alto"):
                fila[k] = _num(fila.get(k))
            fila["es_puerta"] = str(fila.get("es_puerta", "")).strip().lower() in ("1", "true", "si", "sí", "x")
            fila["ruta"] = (manifiesto.parent / fila["foto"]).resolve()
            filas.append(fila)
    return filas


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m depto.ingestar", description=__doc__.splitlines()[0])
    ap.add_argument("carpeta")
    ap.add_argument("--salida", help="por defecto <carpeta>/manifiesto.csv")
    ap.add_argument("--sesion", help="solo las fotos de esta sesión de la página del celular")
    ap.add_argument("--pieza", help="pieza para las fotos que no la traen")
    ap.add_argument("--punto", help="punto para las fotos que no lo traen")
    ap.add_argument("--forzar", action="store_true", help="pisar un manifiesto que ya existe")
    a = ap.parse_args(argv)
    filas = armar(a.carpeta, sesion=a.sesion, pieza=a.pieza, punto=a.punto)
    salida = Path(a.salida) if a.salida else Path(a.carpeta) / "manifiesto.csv"
    try:
        escribir(filas, salida, forzar=a.forzar, carpeta=a.carpeta)
    except FileExistsError as e:
        print(e, file=sys.stderr)
        return 1
    print("\n".join(resumen(filas)))
    for aviso in revisar(filas):
        print("aviso:", aviso)
    print("manifiesto:", salida)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
