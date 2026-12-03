"""Segunda prueba del recorte de personas: arma el kernel, lo corre en Kaggle (CPU), baja los mapas y puntúa
el estado del mundo que sale de cada variante.

    python experimentos/prueba_relleno_v2.py preparar   # arma trabajo/kernel_relleno_v2
    python experimentos/prueba_relleno_v2.py correr     # sube, espera y baja a resultados/prueba_relleno_v2
    python experimentos/prueba_relleno_v2.py analizar   # arma los estados en el PC (sin redes) y los compara

La primera prueba midió cuánto se mueve la profundidad. Esta mide lo que importa para la RCP, con el mismo
núcleo (estado_mundo.construir_estado) que usa el sistema:
- objetivo: el estado de la foto limpia, con la huella de la persona invalidada (lo mejor que puede dar un
  recorte: no ver lo que la persona tapa, sin que nada más cambie);
- variantes: gris y Telea antes de MoGe-2 (lo de hoy) y «después» (MoGe-2 ve a la persona y se invalida su
  huella), todas con la misma huella de 8×6 px;
- controles: la foto limpia en JPEG q80 contra la limpia (ruido de la inferencia) y el objetivo contra la limpia
  sin recortar (cuánto se pierde solo por no ver).
Se puntúa en el marco del piso de cada estado (el que usaría el sistema), sobre una grilla común de 5 cm:
piso libre que en el objetivo es ocupado o peligro (falso libre), piso libre perdido, altura de la cámara, giro
del piso y la zona 1 de RCP (si se movió y si cae sobre algo ocupado). Con persona acostada, la zona se busca
junto a su posición, como haría el gemelo del paciente.
Regla (de la ronda con Astra del 26-11): se descarta cualquier variante que proponga una zona invadida; entre
las demás, la que pierda menos zonas y menos piso libre; si empatan, la más simple.
"""
import base64
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "experimentos"))
import correr  # noqa: E402
import estado_mundo as em  # noqa: E402
import prueba_relleno as v1  # noqa: E402

SLUG = "rcp-espacial-relleno-v2"
KERNEL = RAIZ / "trabajo" / "kernel_relleno_v2"
DESTINO = RAIZ / "resultados" / "prueba_relleno_v2"
VARIANTES = ["gris", "telea", "despues"]
INVADIDA = 0.02      # fracción de la zona sobre celdas ocupadas o de peligro en el objetivo
LAT = np.arange(-8.0, 8.0, em.CELDA) + em.CELDA / 2
GX, GY = np.meshgrid(LAT, LAT)
CODIGO = {0: "desconocido", 1: "libre", 2: "ocupado", 3: "peligro"}


def preparar():
    fotos = [v1.datos_foto(n)[0] for n in v1.FOTOS]
    KERNEL.mkdir(parents=True, exist_ok=True)
    datos = base64.b64encode(json.dumps(dict(fotos=fotos)).encode()).decode()
    codigo = (RAIZ / "experimentos" / "kaggle_relleno_v2.py").read_text(encoding="utf-8")
    codigo = re.sub(r"^DATOS_B64 = .*$", lambda _: f"DATOS_B64 = {datos!r}", codigo, count=1, flags=re.M)
    (KERNEL / "kaggle_relleno_v2.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="kaggle_relleno_v2.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=False, enable_tpu=False, enable_internet=True,
                dataset_sources=[], competition_sources=[], kernel_sources=[], model_sources=[])
    (KERNEL / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"kernel listo en {KERNEL} ({len(codigo) / 1e6:.2f} MB), {len(fotos)} fotos")


def correr_kernel():
    r = correr.kaggle("kernels", "push", "-p", str(KERNEL), check=False)   # sin --accelerator: CPU
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    if not correr.esperar(max_min=180, slug=SLUG):
        print("el kernel no terminó bien; bajo lo que haya")
    DESTINO.mkdir(parents=True, exist_ok=True)
    correr.kaggle("kernels", "output", f"{correr.USUARIO}/{SLUG}", "-p", str(DESTINO), "-o", check=False)
    print("bajado a", DESTINO)


# ---------------------------------------------------------------- puntaje (en el PC, sin redes)

def celdas(ex):
    """Estado de cada punto de la grilla común, mirando la grilla propia del estado."""
    g = ex["grilla"]
    ix, iy, ok = g.indices(np.stack([GX.ravel(), GY.ravel()], 1))
    s = np.zeros(GX.size, np.int8)
    a, b = iy[ok], ix[ok]
    s[ok] = np.select([ex["peligro"][a, b], ex["ocupado"][a, b], ex["libre"][a, b]], [3, 2, 1], 0)
    return s


def en_zona(z):
    c, s = math.cos(math.radians(z["angulo_grados"])), math.sin(math.radians(z["angulo_grados"]))
    dx, dy = GX.ravel() - z["centro"][0], GY.ravel() - z["centro"][1]
    u, v = dx * c + dy * s, -dx * s + dy * c
    return (np.abs(u) <= z["largo_m"] / 2) & (np.abs(v) <= z["ancho_m"] / 2)


def comparar(e, ex, eo, exo):
    """La variante (e, ex) contra el objetivo (eo, exo)."""
    s, t = celdas(ex), celdas(exo)
    a = em.CELDA ** 2
    libre_s, libre_t = s == 1, t == 1
    nz = exo["R"][2] @ ex["R"][2]
    out = dict(
        falso_libre_m2=float((libre_s & ((t == 2) | (t == 3))).sum() * a),
        libre_inventado_m2=float((libre_s & (t == 0)).sum() * a),
        libre_perdido_m2=float((libre_t & ~libre_s).sum() * a),
        iou_libre=float((libre_s & libre_t).sum() / max(1, (libre_s | libre_t).sum())),
        dif_altura_cm=round((e["marco"]["altura_camara_m"] - eo["marco"]["altura_camara_m"]) * 100, 1),
        giro_piso_grados=float(math.degrees(math.acos(min(1.0, abs(float(nz)))))),
        zonas=len(e["candidatos_rcp"]), zonas_objetivo=len(eo["candidatos_rcp"]),
        piso_fiable=bool(e["marco"]["piso_fiable"]), piso_fiable_objetivo=bool(eo["marco"]["piso_fiable"]))
    zs, zo = e["candidatos_rcp"], eo["candidatos_rcp"]
    invadidas = [z["id"] for z in zs if ((t[en_zona(z)] == 2) | (t[en_zona(z)] == 3)).mean() > INVADIDA]
    out.update(zonas_invadidas=invadidas,
               zona1_corrida_m=(round(math.hypot(zs[0]["centro"][0] - zo[0]["centro"][0],
                                                 zs[0]["centro"][1] - zo[0]["centro"][1]), 2)
                                if zs and zo else None),
               zona1_dist_ref_m=zs[0]["distancia_referencia_m"] if zs else None,
               zona1_dist_ref_objetivo_m=zo[0]["distancia_referencia_m"] if zo else None)
    return out


def analizar():
    res = json.loads((DESTINO / "metricas.json").read_text(encoding="utf-8"))
    t = np.array(res["tiempos_s"])
    print(f"{len(t)} inferencias en {res['dispositivo']}: mediana {np.median(t):.1f} s\n")
    filas = []
    for f in res["fotos"]:
        nombre = f["nombre"]
        npz = np.load(DESTINO / f"v2_{nombre}.npz")
        base = np.load(RAIZ / "resultados" / nombre / "mapas.npz", allow_pickle=True)
        nombres = json.loads(str(base["nombres_clases"]))
        id_persona = next(int(k) for k, v in nombres.items() if str(v).split(",")[0].strip() == "person")
        lab = base["etiquetas"][::2, ::2]
        comun = dict(nombres_clases=base["nombres_clases"], rgb=base["rgb"][::2, ::2],
                     intrinsecos=base["intrinsecos"])

        def estado(pref, hueco=None, xy=None):
            P = npz[f"{pref}_P"].astype(np.float32)
            m = dict(comun, puntos=P, normales=npz[f"{pref}_N"].astype(np.float32), valido=npz[f"{pref}_ok"],
                     etiquetas=lab)
            if hueco is not None:
                m.update(valido=m["valido"] & ~hueco, etiquetas=np.where(hueco, id_persona, lab).astype(np.int16),
                         mascara_personas=hueco)
            return em.construir_estado(m, {"paciente_xy": xy} if xy is not None else {})

        ref = estado("ref")
        ruido = comparar(*estado("q80"), *ref)
        filas.append(dict(foto=nombre, caso="ruido q80", variante="q80", **ruido))
        casos = {c["caso"]: c for c in f["casos"] if c["variante"] == "gris"}
        for i, c in sorted(casos.items()):
            hueco = npz[f"c{i}_hueco"]
            xy = None
            if c["postura"] == "acostado":   # la persona es el paciente: su posición la daría el gemelo
                Q = ref[1]["Q"][hueco]
                Q = Q[np.isfinite(Q).all(1)]
                xy = [round(float(v), 2) for v in np.median(Q[:, :2], 0)] if len(Q) else None
            obj = estado("ref", hueco, xy)
            perdida = comparar(*obj, *ref)
            filas.append(dict(foto=nombre, caso=f"{c['postura']} {c['frac_real'] * 100:.0f}%", variante="solo no ver",
                              **perdida))
            for v in VARIANTES:
                filas.append(dict(foto=nombre, caso=f"{c['postura']} {c['frac_real'] * 100:.0f}%", variante=v,
                                  **comparar(*estado(f"c{i}_{v}", hueco, xy), *obj)))
    (DESTINO / "puntaje.json").write_text(json.dumps(filas, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{'foto':5} {'caso':14} {'variante':12} | {'falso libre':>11} {'inventado':>9} {'perdido':>8} "
          f"{'IoU':>5} {'Δalt':>6} {'giro':>5} | {'zonas':>5} {'z1 corrida':>10} invadidas")
    for r in filas:
        print(f"{r['foto'][-3:]:5} {r['caso']:14} {r['variante']:12} | {r['falso_libre_m2']:9.2f}m² "
              f"{r['libre_inventado_m2']:7.2f}m² {r['libre_perdido_m2']:6.2f}m² {r['iou_libre']:5.2f} "
              f"{r['dif_altura_cm']:+5.1f}c {r['giro_piso_grados']:4.1f}° | {r['zonas']}/{r['zonas_objetivo']}   "
              f"{'' if r['zona1_corrida_m'] is None else r['zona1_corrida_m']:>10} {','.join(r['zonas_invadidas'])}")
    print()
    for v in VARIANTES:
        rs = [r for r in filas if r["variante"] == v]
        if not rs:
            continue
        inv = sum(bool(r["zonas_invadidas"]) for r in rs)
        print(f"{v:8}: {len(rs)} casos; con zona invadida {inv}; falso libre mediano "
              f"{np.median([r['falso_libre_m2'] for r in rs]):.2f} m² (máx {max(r['falso_libre_m2'] for r in rs):.2f}); "
              f"libre perdido mediano {np.median([r['libre_perdido_m2'] for r in rs]):.2f} m²; "
              f"zonas perdidas {sum(max(0, r['zonas_objetivo'] - r['zonas']) for r in rs)}")
    return filas


if __name__ == "__main__":
    {"preparar": preparar, "correr": correr_kernel, "analizar": analizar}[sys.argv[1]]()
