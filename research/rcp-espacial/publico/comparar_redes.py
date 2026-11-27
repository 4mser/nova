"""Las redes contra la verdad en los renders de HM3D: MoGe-2 (profundidad) y Mask2Former ADE20K (categorías).

    python -m publico.comparar_redes 00861

Lee resultados/hm3d_<escena>_redes (salida de publico.kaggle_hm3d) y trabajo/hm3d/<escena>_fotos (verdad). Mide:
- profundidad: error relativo mediano de MoGe-2 tal cual (escala métrica) y tras alinear la escala por foto;
- piso: IoU de los píxeles de piso (lo que decide dónde caben las zonas de RCP);
- objetos: para cada objeto de la verdad con ≥ MIN_PX píxeles, la categoría que Mask2Former pone en la mayoría de
  sus píxeles (piso, blando, firme elevado, peligro, estructura, otro).
Escribe comparacion.json y comparacion.html (fotos lado a lado: foto | verdad | Mask2Former) en la carpeta de redes.
"""
import argparse
import base64
import io
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

MIN_PX = 400
NOMBRE_CAT = {0: "sin etiqueta", 1: "piso", 2: "blando", 3: "firme elevado", 4: "peligro", 6: "estructura",
              7: "otro"}
COLOR_CAT = {0: (40, 40, 40), 1: (34, 197, 94), 2: (249, 115, 22), 3: (59, 130, 246), 4: (239, 68, 68),
             6: (148, 163, 184), 7: (234, 179, 8)}


def profundidad(z_pred, valido, z_gt):
    m = valido & np.isfinite(z_pred) & (z_pred > 0) & np.isfinite(z_gt) & (z_gt > 0)
    p, g = z_pred[m].astype(np.float64), z_gt[m].astype(np.float64)
    if len(p) == 0:
        return {"n": 0}
    s = float(np.median(g / p))
    return {"n": int(len(p)), "rel_mediana": float(np.median(np.abs(p - g) / g)), "escala": s,
            "rel_mediana_escalada": float(np.median(np.abs(s * p - g) / g))}


def iou(a, b):
    return int((a & b).sum()), int((a | b).sum())


def por_objeto(inst, cat_de_oid, pred_cat, min_px=MIN_PX):
    filas = []
    ids, n = np.unique(inst, return_counts=True)
    for oid, c in zip(ids, n):
        if oid == 0 or c < min_px or int(oid) not in cat_de_oid:
            continue
        votos = Counter(pred_cat[inst == oid].tolist())
        pred, k = votos.most_common(1)[0]
        filas.append({"oid": int(oid), "px": int(c), "gt": cat_de_oid[int(oid)], "pred": int(pred),
                      "acuerdo": round(k / c, 4)})
    return filas


def _cat_ade(nombres):
    """Las clases de ADE20K con las MISMAS reglas que la verdad (hm3d.categoria), para medir la red y no la
    diferencia de taxonomías (estado_mundo deja silla, mueble o refrigerador en «otro»)."""
    import estado_mundo as em
    from publico import hm3d
    return {int(k): hm3d.categoria(em.limpiar(v)) for k, v in nombres.items()}


def _png(rgb):
    from PIL import Image
    b = io.BytesIO()
    Image.fromarray(rgb).resize((rgb.shape[1] // 3, rgb.shape[0] // 3)).save(b, "JPEG", quality=80)
    return base64.b64encode(b.getvalue()).decode()


def _pintar(cat, foto):
    lut = np.zeros((8, 3), np.uint8)
    for k, c in COLOR_CAT.items():
        lut[k] = c
    return (0.45 * foto + 0.55 * lut[np.clip(cat, 0, 7)]).astype(np.uint8)


def comparar(escena, n_html=24):
    from PIL import Image
    from publico import hm3d
    redes = RAIZ / "resultados" / f"hm3d_{escena}_redes"
    fotos = RAIZ / "trabajo" / "hm3d" / f"{escena}_fotos"
    carpeta = next((RAIZ / "trabajo" / "hm3d" / "escena").glob(f"{escena}-*"))
    clase = {k: v["clase"] for k, v in hm3d.leer_semantica(carpeta).items()}
    cat_gt = {k: hm3d.categoria(c) for k, c in clase.items()}
    cat_pred = _cat_ade(json.loads((redes / "nombres_clases.json").read_text(encoding="utf-8")))
    lut_pred = np.full(max(cat_pred) + 2, 7, np.int64)
    for k, v in cat_pred.items():
        lut_pred[k] = v
    vistas = json.loads((redes / "vistas.json").read_text(encoding="utf-8"))
    prof, filas, piso_i, piso_u, html = [], [], 0, 0, []
    paso = max(1, len(vistas) // n_html)
    for k, nombre in enumerate(vistas):
        z = np.load(redes / f"vista_{k:03d}.npz")
        d = fotos / nombre
        gt = np.load(d / "profundidad.npy").astype(np.float64)
        inst = np.asarray(Image.open(d / "instancia.png")).astype(np.int64)
        lut_gt = np.zeros(max(int(inst.max()), max(cat_gt)) + 1, np.int64)
        for oid, c in cat_gt.items():
            lut_gt[oid] = c
        g_cat = lut_gt[inst]
        etiquetas = z["etiquetas"].astype(np.int64)
        p_cat = np.where(etiquetas >= 0, lut_pred[np.clip(etiquetas, 0, None)], 0)
        r = profundidad(z["z"].astype(np.float64), z["valido"], gt)
        r["foto"] = nombre
        prof.append(r)
        i, u = iou(g_cat == 1, p_cat == 1)
        piso_i, piso_u = piso_i + i, piso_u + u
        for f in por_objeto(inst, cat_gt, p_cat):
            filas.append({**f, "foto": nombre, "clase": clase.get(f["oid"], "?")})
        if k % paso == 0 and len(html) < n_html:
            rgb = np.asarray(Image.open(d / "foto.jpg").convert("RGB"))
            html.append({"foto": nombre, "piso_iou": round(i / u, 3) if u else None,
                         "rel": round(r.get("rel_mediana", float("nan")), 3),
                         "img": [_png(rgb), _png(_pintar(g_cat, rgb)), _png(_pintar(p_cat, rgb))]})
    return resumen(prof, filas, piso_i, piso_u), html


def resumen(prof, filas, piso_i, piso_u):
    ok = [p for p in prof if p["n"]]
    conf = Counter((f["gt"], f["pred"]) for f in filas)
    cats = sorted({f["gt"] for f in filas})
    por_cat = {}
    for c in cats:
        n = sum(v for (g, _), v in conf.items() if g == c)
        por_cat[NOMBRE_CAT[c]] = {"objetos": n, "acierto": round(conf[(c, c)] / n, 3) if n else None}
    peligro_perdido = [f for f in filas if f["gt"] == 4 and f["pred"] != 4]
    return {
        "fotos": len(prof),
        "profundidad": {"rel_mediana": float(np.median([p["rel_mediana"] for p in ok])),
                        "rel_mediana_escalada": float(np.median([p["rel_mediana_escalada"] for p in ok])),
                        "escala_mediana": float(np.median([p["escala"] for p in ok])),
                        "error_escala_p90": float(np.percentile([abs(p["escala"] - 1) for p in ok], 90))},
        "piso_iou": round(piso_i / piso_u, 4) if piso_u else None,
        "objetos": len(filas), "por_categoria": por_cat,
        "confusion": {f"{NOMBRE_CAT[g]} -> {NOMBRE_CAT[p]}": v for (g, p), v in sorted(conf.items())},
        "peligro_perdido": [{k: f[k] for k in ("foto", "oid", "clase", "pred")} for f in peligro_perdido][:20],
    }


PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Redes contra la verdad</title><style>
:root{--bg:#f6f6f3;--fg:#1d1d1b;--suave:#6b6b66;--linea:#d8d8d2}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--fg:#ececec;--suave:#a3a3a0;--linea:#2e2e2c}}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
h1{font-size:19px;margin:0 0 6px}.sub{color:var(--suave)}table{border-collapse:collapse;margin:10px 0}
td,th{border-top:1px solid var(--linea);padding:3px 8px;text-align:left}
.fila{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:14px 0 4px}.fila img{width:100%;border-radius:4px}
.ley span{display:inline-flex;align-items:center;gap:4px;margin-right:12px}.ley i{width:11px;height:11px;border-radius:2px;display:inline-block}
</style></head><body><h1>__TITULO__</h1><div class="sub">__SUB__</div>
<div class="ley sub">__LEYENDA__</div>__TABLAS__
<p class="sub">Cada fila: foto · categorías de la verdad (anotación HM3D) · categorías de Mask2Former ADE20K.</p>__FILAS__</body></html>"""


def pagina(r, html, escena):
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
    p = r["profundidad"]
    ley = "".join(f'<span><i style="background:rgb{COLOR_CAT[k]}"></i>{v}</span>' for k, v in NOMBRE_CAT.items())
    t1 = (f"<table><tr><th>Medida</th><th>Valor</th></tr>"
          f"<tr><td>Fotos</td><td>{r['fotos']}</td></tr>"
          f"<tr><td>MoGe-2: error relativo mediano de profundidad, tal cual</td><td>{p['rel_mediana']:.1%}</td></tr>"
          f"<tr><td>MoGe-2: escala mediana verdad/MoGe (1 = perfecta)</td><td>{p['escala_mediana']:.3f}</td></tr>"
          f"<tr><td>MoGe-2: error de escala del percentil 90 de las fotos</td><td>{p['error_escala_p90']:.1%}</td></tr>"
          f"<tr><td>MoGe-2: error relativo tras alinear la escala por foto</td><td>{p['rel_mediana_escalada']:.1%}</td></tr>"
          f"<tr><td>Mask2Former: IoU del piso</td><td>{r['piso_iou']:.1%}</td></tr>"
          f"<tr><td>Objetos de la verdad comparados (≥{MIN_PX} px por foto)</td><td>{r['objetos']}</td></tr></table>")
    t2 = "<table><tr><th>Categoría verdadera</th><th>Objetos</th><th>Mask2Former acierta</th></tr>" + "".join(
        f"<tr><td>{esc(k)}</td><td>{v['objetos']}</td><td>{v['acierto']:.0%}</td></tr>"
        for k, v in r["por_categoria"].items()) + "</table>"
    filas = "".join(f'<div class="sub">{esc(h["foto"])} · '
                    + (f'IoU del piso {h["piso_iou"]:.0%}' if h["piso_iou"] is not None else "sin piso a la vista")
                    + f' · error de profundidad de MoGe-2 {h["rel"]:.1%}</div>'
                    f'<div class="fila">' + "".join(f'<img alt="" src="data:image/jpeg;base64,{b}">' for b in h["img"])
                    + "</div>" for h in html)
    return (PAGINA.replace("__TITULO__", f"Redes contra la verdad · casa HM3D {escena}")
            .replace("__SUB__", "MoGe-2 (profundidad) y Mask2Former ADE20K (categorías) sobre los renders, comparados "
                                "con la profundidad y la anotación semántica de HM3D.")
            .replace("__LEYENDA__", ley).replace("__TABLAS__", t1 + t2).replace("__FILAS__", filas))


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m publico.comparar_redes")
    ap.add_argument("escena", default="00861")
    a = ap.parse_args(argv)
    r, html = comparar(a.escena)
    redes = RAIZ / "resultados" / f"hm3d_{a.escena}_redes"
    (redes / "comparacion.json").write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
    (redes / "comparacion.html").write_text(pagina(r, html, a.escena), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "peligro_perdido"}, indent=1, ensure_ascii=False))
    print("peligro perdido:", r["peligro_perdido"][:8])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
