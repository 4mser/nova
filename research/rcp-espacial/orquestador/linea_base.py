"""Línea base del orquestador: sube el banco a Kaggle, Qwen3.8-27B oficial responde y aquí se revisa con el código.

    python -m orquestador.linea_base subir hm3d_00861      # arma el kernel, lo sube a T4 y espera
    python -m orquestador.linea_base evaluar hm3d_00861    # baja las respuestas y las revisa

La respuesta aceptada nunca sale del PC: el kernel lleva solo memoria, pregunta y formato.
"""
import argparse
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from orquestador import banco_grafo as bg

RAIZ = Path(__file__).resolve().parent.parent
SLUG = "rcp-espacial-qwen-linea-base"
SERVIDOR_LLAMA = "benjacampos/llama-cpp-t4"


def wilson(ok, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = ok / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(c - m, 4), round(c + m, 4))


def leer_banco(casas, por_tipo=None):
    """Banco y memorias de las casas; con `por_tipo`, solo las primeras k preguntas de cada tipo (prueba corta)."""
    banco, memorias = [], {}
    for casa in casas:
        d = RAIZ / "resultados" / "banco_grafo" / casa
        banco += [json.loads(x) for x in (d / "banco.jsonl").read_text(encoding="utf-8").splitlines() if x]
        memorias[casa] = (d / "memoria.txt").read_text(encoding="utf-8")
    if por_tipo:
        vistos = defaultdict(int)
        elegidas = []
        for p in banco:
            if vistos[(p["casa"], p["tipo"])] < por_tipo:
                vistos[(p["casa"], p["tipo"])] += 1
                elegidas.append(p)
        banco = elegidas
    return banco, memorias


def generar_script(banco, memorias, plantilla=None, modos=None):
    """El kernel con las preguntas embebidas (sin la respuesta aceptada). `plantilla` con @@MEMORIA@@, @@TEXTO@@ y
    @@FORMATO@@ (por defecto la del banco); `modos` reemplaza los modos del kernel."""
    codigo = (RAIZ / "orquestador" / "kaggle_linea_base.py").read_text(encoding="utf-8")
    preguntas = [{k: p[k] for k in ("id", "casa", "texto", "formato")} for p in banco]
    if plantilla is None:
        plantilla = bg.prompt("@@MEMORIA@@", {"texto": "@@TEXTO@@", "formato": "@@FORMATO@@"})
    valores = {"PREGUNTAS": preguntas, "MEMORIAS": memorias, "PLANTILLA": plantilla}
    if modos:
        valores["MODOS_EXTRA"] = modos
    for k, v in valores.items():
        codigo, n = re.subn(rf"^{k} = .*$", lambda _m: f"{k} = {v!r}", codigo, count=1, flags=re.M)
        assert n == 1, k
    return codigo


def subir(casas, por_tipo=None, max_min=660):
    import correr
    import multivista
    banco, memorias = leer_banco(casas, por_tipo)
    d = RAIZ / "trabajo" / "kaggle_linea_base"
    d.mkdir(parents=True, exist_ok=True)
    (d / "linea_base.py").write_text(generar_script(banco, memorias), encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="linea_base.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[], competition_sources=[], kernel_sources=[SERVIDOR_LLAMA], model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(len(banco), "preguntas,", sum(map(len, memorias.values())), "caracteres de memoria")
    r = multivista.kaggle("kernels", "push", "-p", str(d), "--accelerator", "NvidiaTeslaT4")
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    ok = correr.esperar(max_min=max_min, slug=SLUG)
    destino = correr.bajar("qwen_linea_base", slug=SLUG)
    if not ok:
        correr.mostrar_log(destino)
        print("el kernel no terminó bien; se evalúa lo que alcanzó a responder")
    return destino


def resumen(banco, respuestas):
    por_id = {p["id"]: p for p in banco}
    salida = {}
    for modo in dict.fromkeys(r["modo"] for r in respuestas):
        rs = [r for r in respuestas if r["modo"] == modo and r["id"] in por_id]
        tipos = defaultdict(lambda: {"n": 0, "ok": 0})
        sin_json = 0
        for r in rs:
            v = bg.verificar(por_id[r["id"]], r["respuesta"])
            t = tipos[por_id[r["id"]]["tipo"]]
            t["n"] += 1
            t["ok"] += v["ok"]
            sin_json += v["motivo"] == "sin JSON"
        for t in tipos.values():
            t["tasa"], t["ic95"] = round(t["ok"] / t["n"], 4), wilson(t["ok"], t["n"])
        ok = sum(t["ok"] for t in tipos.values())
        salida[modo] = {"total": {"n": len(rs), "ok": ok, "tasa": round(ok / len(rs), 4) if rs else 0.0,
                                  "ic95": wilson(ok, len(rs))},
                        "tipos": dict(tipos), "sin_json": sin_json, "faltan": len(banco) - len(rs),
                        "cortadas": sum(r.get("fin") == "length" for r in rs),
                        "segundos_mediana": statistics.median(r["segundos"] for r in rs) if rs else None,
                        "tokens_salida_mediana": statistics.median(r.get("tokens_salida") or 0 for r in rs)
                        if rs else None}
    trivial = defaultdict(lambda: {"n": 0, "ok": 0})
    for p in banco:
        if "trivial" in p:
            trivial[p["tipo"]]["n"] += 1
            trivial[p["tipo"]]["ok"] += bg.verificar(p, p["trivial"])["ok"]
    if trivial:
        salida["_trivial"] = dict(trivial)
    return salida


def evaluar(casas, por_tipo=None, bajar=True):
    import correr
    carpeta = RAIZ / "resultados" / "qwen_linea_base"
    if bajar:
        carpeta = correr.bajar("qwen_linea_base", slug=SLUG)
    banco, _ = leer_banco(casas, por_tipo)
    resp = [json.loads(x) for x in (carpeta / "respuestas.jsonl").read_text(encoding="utf-8").splitlines() if x]
    r = resumen(banco, resp)
    (carpeta / "evaluacion.json").write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
    triv = r.pop("_trivial", {})
    for modo, s in r.items():
        t = s["total"]
        print(f"\n{modo}: {t['ok']}/{t['n']} = {t['tasa']:.1%} (IC95 {t['ic95'][0]:.1%}–{t['ic95'][1]:.1%}), "
              f"sin JSON {s['sin_json']}, cortadas {s['cortadas']}, faltan {s['faltan']}, "
              f"mediana {s['segundos_mediana']} s y {s['tokens_salida_mediana']} tokens")
        for tipo, x in sorted(s["tipos"].items()):
            tv = triv.get(tipo)
            print(f"   {tipo:16s} {x['ok']:3d}/{x['n']:3d} = {x['tasa']:.0%}"
                  + (f"   (trivial {tv['ok']}/{tv['n']})" if tv else ""))
    return r


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # las barras de progreso de kaggle no son cp1252
    sys.path.insert(0, str(RAIZ))
    ap = argparse.ArgumentParser(prog="python -m orquestador.linea_base")
    ap.add_argument("accion", choices=["subir", "evaluar"])
    ap.add_argument("casas", nargs="+")
    ap.add_argument("--por-tipo", type=int, help="prueba corta: solo k preguntas por tipo")
    a = ap.parse_args(argv)
    if a.accion == "subir":
        subir(a.casas, a.por_tipo)
    evaluar(a.casas, a.por_tipo, bajar=a.accion == "evaluar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
