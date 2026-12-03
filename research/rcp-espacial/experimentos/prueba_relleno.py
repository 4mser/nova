"""Prueba del relleno para MoGe-2: arma el kernel, lo sube a Kaggle (CPU), baja las métricas y decide.

    python experimentos/prueba_relleno.py preparar   # arma trabajo/kernel_relleno y una vista previa de las siluetas
    python experimentos/prueba_relleno.py correr     # sube, espera y baja a resultados/prueba_relleno
    python experimentos/prueba_relleno.py analizar   # tabla y veredicto contra los umbrales

Las redes corren solo en Kaggle. En el PC se leen los mapas.npz ya guardados, sin correr redes.
Umbrales de partida (ronda con Astra del 25-11; son de ingeniería, sin validar con medidas):
    P95 de |ΔZ| fuera del anillo de 16 px ≤ 5 cm, en el anillo ≤ 10 cm, escala ≤ 2 %, giro del piso ≤ 2°,
    altura de la cámara ≤ 5 cm. Si gris y Telea pasan, se elige gris (más simple).
"""
import base64
import json
import re
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import correr  # noqa: E402

SLUG = "rcp-espacial-relleno"
FOTOS = ["vivo_20261125_111249_896", "vivo_20261125_111256_917", "vivo_20261125_111307_835",
         "vivo_20261125_111319_248"]   # las 4 de piso bueno (las otras 3 tomaron la pizarra o un muro)
POSTURAS = ["de pie", "acostado"]
TAMANOS = [0.05, 0.15, 0.30]
UMBRAL = dict(p95_dz_resto_cm=5.0, p95_dz_anillo_cm=10.0, escala_pct=2.0, giro_piso_grados=2.0, dif_altura_cm=5.0)
KERNEL = RAIZ / "trabajo" / "kernel_relleno"
DESTINO = RAIZ / "resultados" / "prueba_relleno"


def plano(P):
    c = P.mean(0)
    n = np.linalg.svd(P - c, full_matrices=False)[2][-1]
    d = -n @ c
    return (-n, -d) if d < 0 else (n, d)


def datos_foto(nombre):
    m = np.load(RAIZ / "resultados" / nombre / "mapas.npz", allow_pickle=True)
    P, ok = m["puntos"].astype(np.float64), m["valido"] & np.isfinite(m["puntos"]).all(-1)
    nombres = {int(k): v for k, v in json.loads(str(m["nombres_clases"])).items()}
    piso_id = [k for k, v in nombres.items() if v.strip() == "floor"]
    piso = ok & np.isin(m["etiquetas"], piso_id)
    # ajuste robusto: algunos píxeles etiquetados piso no lo son; se recorta y se vuelve a ajustar
    Q = P[piso]
    n, d = plano(Q)
    for corte in (np.median, lambda r: 0.03):
        r = np.abs(Q @ n + d)
        Q = Q[r <= corte(r)]
        n, d = plano(Q)
    resid = np.abs(Q @ n + d)
    jpg, fov, tam = correr.preparar_foto(RAIZ / "fotos" / f"{nombre}.jpg", f"relleno_{nombre}")
    H, W = P.shape[:2]
    assert tam == (W, H), (tam, P.shape)
    v, u = np.nonzero(piso)
    cu, cv_centro, cv_pies = float(np.median(u)), float(np.median(v)), float(np.percentile(v, 75))
    casos = []
    for postura in POSTURAS:
        for frac in TAMANOS:
            if postura == "de pie":
                alto = np.sqrt(frac * H * W / 0.24)
                casos.append(dict(postura=postura, frac=frac, cu=cu, cv=float(np.clip(cv_pies, alto + 4, H - 2))))
            else:
                casos.append(dict(postura=postura, frac=frac, cu=cu, cv=cv_centro))
    print(f"{nombre}: fov {fov:.2f}, piso {piso.sum()} px, residuo mediano {np.median(resid) * 100:.1f} cm, "
          f"cámara a {d:.2f} m")
    return dict(nombre=nombre, fov=fov, jpg=base64.b64encode(jpg).decode(), plano_n=n.tolist(), plano_d=float(d),
                casos=casos), m["rgb"]


def preparar():
    sys.path.insert(0, str(RAIZ / "experimentos"))
    import kaggle_relleno as kr
    fotos, previa = [], []
    for nombre in FOTOS:
        f, rgb = datos_foto(nombre)
        fotos.append(f)
        H, W = rgb.shape[:2]
        fila = []
        for c in f["casos"]:
            x = rgb.copy()
            x[kr.dilatar(kr.silueta(H, W, c["postura"], c["frac"], c["cu"], c["cv"]), 4, 3)] = 127
            fila.append(x[::4, ::4])
        previa.append(np.concatenate(fila, 1))
    from PIL import Image
    KERNEL.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.concatenate(previa, 0)).save(KERNEL / "previa_siluetas.png")
    datos = base64.b64encode(json.dumps(dict(fotos=fotos)).encode()).decode()
    codigo = (RAIZ / "experimentos" / "kaggle_relleno.py").read_text(encoding="utf-8")
    codigo = re.sub(r"^DATOS_B64 = .*$", lambda _: f"DATOS_B64 = {datos!r}", codigo, count=1, flags=re.M)
    (KERNEL / "kaggle_relleno.py").write_text(codigo, encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="kaggle_relleno.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=False, enable_tpu=False, enable_internet=True,
                dataset_sources=[], competition_sources=[], kernel_sources=[], model_sources=[])
    (KERNEL / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"kernel listo en {KERNEL} ({len(codigo) / 1e6:.2f} MB); vista previa en previa_siluetas.png")


def correr_kernel():
    r = correr.kaggle("kernels", "push", "-p", str(KERNEL), check=False)   # sin --accelerator: CPU
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    if not correr.esperar(max_min=150, slug=SLUG):
        print("el kernel no terminó bien; bajo lo que haya")
    DESTINO.mkdir(parents=True, exist_ok=True)
    correr.kaggle("kernels", "output", f"{correr.USUARIO}/{SLUG}", "-p", str(DESTINO), "-o", check=False)
    print("bajado a", DESTINO)


def pasa(c):
    fallas = []
    for k, lim in UMBRAL.items():
        v = abs(c["escala"] - 1) * 100 if k == "escala_pct" else c.get(k)
        if v is not None and abs(v) > lim:
            fallas.append(f"{k} {abs(v):.1f}>{lim:g}")
    return fallas


def analizar():
    res = json.loads((DESTINO / "metricas.json").read_text(encoding="utf-8"))
    t = np.array(res["tiempos_s"])
    print(f"{len(t)} inferencias en {res['dispositivo']}: mediana {np.median(t):.1f} s por inferencia\n")
    peor = {}
    for f in res["fotos"]:
        for c in f["casos"]:
            fallas = pasa(c)
            clave = (c["relleno"], c["postura"], c["frac"])
            peor.setdefault(clave, []).append((f["nombre"][-10:], c, fallas))
    print(f"{'relleno':6} {'postura':9} {'área':>5} | {'P95 resto':>9} {'P95 anillo':>10} {'escala':>7} "
          f"{'giro piso':>9} {'Δaltura':>8} | pasa")
    veredicto = {}
    for (relleno, postura, frac), filas in sorted(peor.items()):
        for nom, c, fallas in filas:
            print(f"{relleno:6} {postura:9} {c['frac_real'] * 100:4.0f}% | {c['p95_dz_resto_cm']:8.1f}c "
                  f"{(c['p95_dz_anillo_cm'] or 0):9.1f}c {(c['escala'] - 1) * 100:+6.1f}% "
                  f"{c.get('giro_piso_grados', float('nan')):8.2f}° {c.get('dif_altura_cm', float('nan')):+7.1f}c | "
                  f"{'sí' if not fallas else 'no: ' + ', '.join(fallas)}  [{nom}]")
            veredicto.setdefault(relleno, []).append(not fallas)
    print()
    for relleno, oks in veredicto.items():
        print(f"{relleno}: pasa {sum(oks)} de {len(oks)} casos")
    return res


if __name__ == "__main__":
    {"preparar": preparar, "correr": correr_kernel, "analizar": analizar}[sys.argv[1]]()
