"""Fase 2 del modo departamento: registrar todas las fotos de un manifiesto con MapAnything (Kaggle, GPU) y evaluar.

    python -m depto.registrar subir   trabajo/depto/manifiesto.csv --nombre ronda_cocina
    python -m depto.registrar evaluar trabajo/depto/manifiesto.csv --nombre ronda_cocina

subir: arma un dataset privado con lo que el núcleo ya calculó por foto (resultados/<foto>/mapas.npz: imagen,
profundidad de MoGe-2 e intrínsecos), sube depto/kaggle_registro.py como kernel privado con GPU T4, espera y baja
la salida a resultados/depto_<nombre>/. No recalcula MoGe-2 ni Mask2Former: si una foto no tiene su mapas.npz,
primero hay que procesarla (como hoy, foto por foto).
evaluar: el núcleo de cada foto (piso y grilla, sin redes) + las poses de cada modo -> marco común del piso,
poses_<modo>.json y la prueba de la ronda contra el giroscopio (depto/registro.py, umbrales fijados antes).
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from depto import ingestar  # noqa: E402
from depto import registro as rg  # noqa: E402

SLUG = "rcp-espacial-depto-registro"
DATASET = "benjacampos/rcp-espacial-depto-vistas"     # privado
TRABAJO = RAIZ / "trabajo" / "depto"


def carpeta_nucleo(fila):
    return RAIZ / "resultados" / Path(fila["foto"]).stem


def kaggle(*args):
    import multivista
    return multivista.kaggle(*args)


# ---------------------------------------------------------------- subir

def preparar_dataset(filas, destino):
    destino = Path(destino)
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    import multivista
    faltan = [f["foto"] for f in filas if not (carpeta_nucleo(f) / "mapas.npz").exists()]
    if faltan:
        sys.exit("estas fotos no tienen su mapas.npz (procésalas primero): " + ", ".join(faltan))
    for k, f in enumerate(filas):
        m = np.load(carpeta_nucleo(f) / "mapas.npz", allow_pickle=False)
        H, W = m["puntos"].shape[:2]
        np.savez_compressed(destino / f"vista_{k:02d}.npz", rgb=m["rgb"], z=m["puntos"][..., 2].astype(np.float16),
                            valido=m["valido"], K=multivista.intrinsecos_px(m["intrinsecos"], W, H).astype(np.float32))
    (destino / "vistas.json").write_text(json.dumps([Path(f["foto"]).stem for f in filas]), encoding="utf-8")
    (destino / "dataset-metadata.json").write_text(json.dumps(
        {"title": DATASET.split("/")[1], "id": DATASET, "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
    return sum(p.stat().st_size for p in destino.glob("vista_*.npz"))


def subir_dataset(destino, mensaje):
    st = kaggle("datasets", "status", DATASET)
    if st.returncode == 0 and "ready" in (st.stdout + st.stderr).lower():
        r = kaggle("datasets", "version", "-p", str(destino), "-m", mensaje, "-r", "skip")
    else:
        r = kaggle("datasets", "create", "-p", str(destino), "-r", "skip")
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el dataset")
    t0 = time.time()
    time.sleep(10)
    while time.time() - t0 < 600:
        if "ready" in (kaggle("datasets", "status", DATASET).stdout or "").lower():
            print(f"dataset listo en {time.time() - t0:.0f} s")
            return
        time.sleep(10)
    sys.exit("el dataset no quedó listo en 10 min")


def generar_kernel(nombre, modos, destino):
    import correr
    codigo = (RAIZ / "depto" / "kaggle_registro.py").read_text(encoding="utf-8")
    for k, v in {"NOMBRE": nombre, "MODOS": list(modos)}.items():
        codigo, n = re.subn(rf"^{k} = .*$", lambda _m: f"{k} = {v!r}", codigo, count=1, flags=re.M)
        assert n == 1, k
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "depto_registro.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="depto_registro.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[DATASET], competition_sources=[], kernel_sources=[], model_sources=[])
    (destino / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return destino


def subir(manifiesto, nombre, modos, max_min=60):
    import correr
    filas = ingestar.leer(manifiesto)
    print(f"{len(filas)} fotos del manifiesto")
    tam = preparar_dataset(filas, TRABAJO / "dataset_registro")
    print(f"dataset: {tam / 1e6:.1f} MB")
    subir_dataset(TRABAJO / "dataset_registro", f"depto {nombre}")
    d = generar_kernel(f"depto_{nombre}", modos, TRABAJO / "kernel_registro")
    r = kaggle("kernels", "push", "-p", str(d), "--accelerator", "NvidiaTeslaT4")
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    ok = correr.esperar(max_min=max_min, slug=SLUG)
    destino = correr.bajar(f"depto_{nombre}", slug=SLUG)
    if not ok:
        correr.mostrar_log(destino)
        sys.exit("FALLÓ o se acabó el tiempo: arriba está el final del log")
    return destino


# ---------------------------------------------------------------- evaluar

def nucleo_de_foto(fila, cache):
    """Piso y grilla del núcleo de una foto (estado_mundo, sin redes), guardados en `cache` para no repetirlos."""
    archivo = Path(cache) / f"{Path(fila['foto']).stem}.npz"
    if archivo.exists():
        z = np.load(archivo)
        return {k: z[k] for k in z.files}
    import estado_mundo as em
    import mapa_vivo
    carpeta = carpeta_nucleo(fila)
    m = dict(np.load(carpeta / "mapas.npz", allow_pickle=False))
    info = json.loads((carpeta / "info.json").read_text()) if (carpeta / "info.json").exists() else {}
    estado, ex = em.construir_estado(m, info)
    return guardar_nucleo(archivo, estado, ex)


def guardar_nucleo(archivo, estado, ex):
    """Lo que el modo departamento guarda del núcleo de una foto (piso y centros de celda), en `archivo`."""
    import mapa_vivo
    g = ex["grilla"]
    grilla = {"x0": float(g.x0), "y0": float(g.y0), "libre": ex["libre"], "ocupado": ex["ocupado"],
              "peligro": ex["peligro"]}
    c = mapa_vivo._centros(grilla)
    salida = {"R": ex["R"], "O": ex["O"], "altura": np.float64(estado["marco"]["altura_camara_m"]),
              "fiable": np.bool_(estado["marco"]["piso_fiable"]), "libre": c["libre"], "ocupado": c["ocupado"],
              "peligro": c["peligro"]}
    archivo = Path(archivo)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(archivo, **salida)
    return salida


def en_comun(xy, nuc, T, marco):
    if len(xy) == 0:
        return np.zeros((0, 2))
    Q = np.column_stack([xy, np.zeros(len(xy))])
    return rg.foto_a_comun(Q, nuc["R"], nuc["O"], T, marco)[:, :2]


def pose_comun(T, marco):
    M = np.eye(4)
    M[:3, :3] = marco["Rg"]
    M[:3, 3] = -marco["Rg"] @ marco["o"]
    return M @ T


def evaluar(manifiesto, nombre):
    import mapa_vivo
    carpeta = RAIZ / "resultados" / f"depto_{nombre}"
    filas = ingestar.leer(manifiesto)
    reg = np.load(carpeta / "registro.npz")
    info = json.loads((carpeta / "registro.json").read_text(encoding="utf-8"))
    nombres = [Path(f["foto"]).stem for f in filas]
    if info.get("vistas") and info["vistas"] != nombres:
        sys.exit("el registro no es de estas fotos (o no en este orden)")
    nucs = [nucleo_de_foto(f, carpeta / "nucleo") for f in filas]
    pisos = [(n["R"][2], float(n["altura"])) if bool(n["fiable"]) else None for n in nucs]
    rumbos = [f["rumbo"] for f in filas]
    hay_rumbo = all(r is not None for r in rumbos)
    informe = {"fotos": nombres, "pase": rg.PASE_RONDA, "modos": {}, "kernel": {k: info.get(k) for k in
                                                                               ("tiempos", "errores", "dispositivo",
                                                                                "versiones")}}
    if hay_rumbo:   # línea base: el giroscopio con el pivote de 30 cm (mapa_vivo)
        rel = [rg.envolver(r - rumbos[0]) for r in rumbos]
        gir = [(mapa_vivo.al_mapa(n["libre"], r), mapa_vivo.al_mapa(n["ocupado"], r)) for n, r in zip(nucs, rel)]
        informe["giroscopio"] = {"cierre_grilla": rg.comparar_grillas(*gir[-1], *gir[0]),
                                 "vecinos_grilla": [rg.comparar_grillas(*gir[i], *gir[i + 1])
                                                    for i in range(len(gir) - 1)]}
    modos = [k[:-len("_poses")] for k in reg.files if k.endswith("_poses")]
    for modo in modos:
        poses = reg[f"{modo}_poses"].astype(np.float64)
        marco = rg.marco_comun(poses, pisos)
        cams = rg.camaras_en_comun(poses, marco)
        grillas = [(en_comun(n["libre"], n, T, marco), en_comun(n["ocupado"], n, T, marco))
                   for n, T in zip(nucs, poses)]
        ev = rg.evaluar_ronda(cams, rumbos, [float(n["altura"]) for n in nucs], grillas) if hay_rumbo else None
        focal = reg[f"{modo}_intr"][:, 0, 0] / reg[f"{modo}_intr_in"][:, 0, 0]
        informe["modos"][modo] = {
            "pisos_usados": marco["n_pisos"], "angulos_piso": marco["angulos_piso"], "camaras": cams,
            "focal_salida_entrada": focal.tolist(), "escala": reg[f"{modo}_escala"].tolist(),
            "razon_profundidad": reg[f"{modo}_razon_profundidad"].tolist(), "conf": reg[f"{modo}_conf"].tolist(),
            "prueba_ronda": ev}
        poses_json = {nom: {"pose_camara_a_comun": pose_comun(T, marco).round(5).tolist(),
                            "altura_m": round(c["altura"], 3), "rumbo": round(c["rumbo"], 2),
                            "angulo_piso_grados": None if a is None else round(a, 2)}
                      for nom, T, c, a in zip(nombres, poses, cams, marco["angulos_piso"])}
        (carpeta / f"poses_{modo}.json").write_text(json.dumps(poses_json, indent=1), encoding="utf-8")
    informe["elegido"] = elegir(informe)
    if informe["elegido"]:
        m = informe["elegido"]
        entrega = {"modo": m, "calidad": calidad(informe["modos"][m]),
                   "fotos": json.loads((carpeta / f"poses_{m}.json").read_text(encoding="utf-8"))}
        (carpeta / "poses.json").write_text(json.dumps(entrega, indent=1, default=float), encoding="utf-8")
    (carpeta / "evaluacion.json").write_text(json.dumps(informe, indent=1, default=float), encoding="utf-8")
    texto = resumen(informe)
    (carpeta / "evaluacion.txt").write_text(texto, encoding="utf-8")
    print(texto)
    return informe


PREFERIDO = "calibrado"   # no usa la profundidad de MoGe-2: la pose no sale de la misma fuente que las grillas


def elegir(informe, preferido=PREFERIDO):
    """El modo cuyas poses se usan: el preferido si pasa la prueba de la ronda; si no, el primero que pase."""
    pasan = [m for m, d in informe["modos"].items() if d["prueba_ronda"] and d["prueba_ronda"]["pasa"]]
    if preferido in pasan:
        return preferido
    return pasan[0] if pasan else None


def calidad(d):
    """Lo que acompaña a poses.json: criterios de la ronda y las cifras que los sostienen."""
    ev = d["prueba_ronda"] or {}
    return {"pasa": ev.get("pasa"), "criterios": ev.get("criterios"), "giro_max_error": ev.get("giro_max_error"),
            "cierre_giro_error": (ev.get("cierre") or {}).get("error"), "cierre_grilla": ev.get("cierre_grilla"),
            "altura_rango_m": ev.get("altura_rango_m"), "altura_vs_moge_mediana_m": ev.get("altura_vs_moge_mediana_m"),
            "angulo_piso_max": max((a for a in d["angulos_piso"] if a is not None), default=None),
            "focal_salida_entrada": [min(d["focal_salida_entrada"]), max(d["focal_salida_entrada"])],
            "traslacion": ev.get("traslacion")}


def _f(x, fmt="{:.2f}"):
    return "-" if x is None else fmt.format(x)


def resumen(inf):
    L = [f"Registro de {len(inf['fotos'])} fotos. Umbrales fijados antes de correr: {inf['pase']}"]
    errores = (inf.get("kernel") or {}).get("errores") or []
    if errores:
        L.append("\nERRORES DEL KERNEL:\n  " + "\n  ".join(errores))
    if not inf["modos"]:
        L.append("\nNINGÚN MODO DEVOLVIÓ POSES: no hay nada que evaluar.")
    if "giroscopio" in inf:
        c = inf["giroscopio"]["cierre_grilla"]
        L.append(f"\nGiroscopio (línea base): cierre {len(inf['fotos'])}->1 área {c['area_m2']:.2f} m², acuerdo "
                 f"{_f(c['acuerdo'], '{:.0%}')}, borde p90 {_f(c['borde_p90_m'])} m")
    for modo, d in inf["modos"].items():
        L.append(f"\n== {modo}: pisos usados {d['pisos_usados']}")
        L.append("  focal salida/entrada: " + ", ".join(f"{x:.2f}" for x in d["focal_salida_entrada"]))
        L.append("  profundidad salida/MoGe-2: " + ", ".join(_f(x) for x in d["razon_profundidad"]))
        L.append("  piso contra el común (°): " + ", ".join(_f(x, "{:.1f}") for x in d["angulos_piso"]))
        ev = d["prueba_ronda"]
        if ev is None:
            continue
        L.append("  par   giro   celular  error")
        for p in ev["pares"] + [ev["cierre"]]:
            L.append(f"  {p['par'][0]:>2}-{p['par'][1]:<2} {p['giro']:6.1f}  {p['giro_celular']:6.1f}  {p['error']:+6.1f}")
        L.append(f"  altura: rango {ev['altura_rango_m']:.2f} m, |vs MoGe-2| mediana {ev['altura_vs_moge_mediana_m']:.3f} m")
        L.append(f"  centros vs pivote de 30 cm: mediana {ev['centros_vs_pivote_mediana_m']:.2f} m -> {ev['traslacion']}")
        if "cierre_grilla" in ev:
            c = ev["cierre_grilla"]
            L.append(f"  cierre por solape: área {c['area_m2']:.2f} m², acuerdo {_f(c['acuerdo'], '{:.0%}')}, "
                     f"borde p90 {_f(c['borde_p90_m'])} m")
            L.append("  vecinos (acuerdo / borde p90): " + ", ".join(
                f"{_f(v['acuerdo'], '{:.0%}')}/{_f(v['borde_p90_m'])}" for v in ev["vecinos_grilla"]))
        L.append("  criterios: " + ", ".join(f"{k} {'sí' if v else 'NO'}" for k, v in ev["criterios"].items()))
        L.append(f"  -> {'PASA' if ev['pasa'] else 'NO PASA'}")
    if "elegido" in inf:
        L.append(f"\nPoses elegidas (poses.json): {inf['elegido'] or 'ninguna, ningún modo pasa'}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m depto.registrar")
    ap.add_argument("accion", choices=["subir", "evaluar"])
    ap.add_argument("manifiesto")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--modos", default="completo,calibrado,solo_imagen")
    ap.add_argument("--max-min", type=int, default=60)
    a = ap.parse_args(argv)
    if a.accion == "subir":
        subir(a.manifiesto, a.nombre, a.modos.split(","), a.max_min)
    evaluar(a.manifiesto, a.nombre)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
