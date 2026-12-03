"""Demo del orquestador en la casa HM3D 00861: un paro simulado, el protocolo fijo y la decisión del Qwen.

    python -m orquestador.demo escenario     # arma el escenario y el plan del protocolo (sin redes, en el PC)
    python -m orquestador.demo kaggle        # el Qwen3.8-27B oficial decide en Kaggle (2×T4) y se baja su respuesta
    python -m orquestador.demo validar       # el código revisa la decisión del Qwen
    (el video: python -m orquestador.video_demo)

Capas, como en el diseño: el protocolo fijo (aviso.planificar, código, milisegundos) reparte los roles y da las
instrucciones de compresiones en el acto; el Qwen orquesta alrededor (dónde se hace la RCP, ruta del DEA, mensajes de
coordinación) y el código valida lo que propone antes de mostrarlo. Los roles y las compresiones no los cambia el LLM.
Sale todo en resultados/demo_orquestador/.
"""
import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
SALIDA = RAIZ / "resultados" / "demo_orquestador"
CACHE = RAIZ / "trabajo" / "demo_orquestador"
ESCENA = "00861-GLAQ4DNUx5U"
SLUG = "rcp-espacial-qwen-demo"
AHORA = 1000.0
ALTURA_CAMA_M = 0.6

SISTEMA = (
    "Eres el orquestador de un sistema que guía una RCP en una casa. Un protocolo fijo en código ya repartió los "
    "roles y ya dio las instrucciones de compresiones: eso no lo cambias. Tú decides alrededor del protocolo, con "
    "lo que dicen la memoria del grafo del mundo y los hechos del momento: dónde se hace la RCP (quedarse, bajar al "
    "piso ahí mismo o trasladar a una zona de RCP), por qué piezas pasa quien trae el DEA y qué mensaje corto de "
    "coordinación recibe cada persona. Usa solo hechos de la memoria y del momento; si algo no consta, dilo. "
    "Termina con un único objeto JSON con el formato pedido.")
FORMATO = ('{"lugar_rcp": {"accion": "quedarse | bajar_al_piso | trasladar", "zona": "<id de zona o ninguna>", '
           '"motivo": "<una frase>"}, "ruta_dea": ["<pieza>", "..."], '
           '"mensajes": [{"para": "<P#>", "texto": "<máximo 25 palabras>"}], "riesgos": ["<frase>"]}')


def _verdad():
    archivo = CACHE / "verdad.pkl"
    if archivo.exists():
        return pickle.loads(archivo.read_bytes())
    from publico import hm3d
    v = hm3d.verdad(ESCENA)
    datos = {k: v[k] for k in ("arbol", "grillas", "objetos", "zonas", "conexiones", "plantas", "piezas")}
    CACHE.mkdir(parents=True, exist_ok=True)
    archivo.write_bytes(pickle.dumps(datos))
    return datos


def _libre_cercana(gr, xy, j=None):
    """Centro de la celda libre más cercana a xy (opcionalmente con etiqueta j de la grilla de piezas)."""
    g, libre = gr["g"], gr["libre"]
    m = libre if j is None else libre & (gr["reg"] == j)
    iy, ix = np.nonzero(m)
    cx, cy = g.centro(ix, iy)
    k = int(np.argmin((cx - xy[0]) ** 2 + (cy - xy[1]) ** 2))
    return (round(float(cx[k]), 3), round(float(cy[k]), 3))


def _pieza_en(gr, nombres_reg, xy):
    g = gr["g"]
    ix, iy = int((xy[0] - g.x0) // 0.05), int((xy[1] - g.y0) // 0.05)
    j = int(gr["reg"][iy, ix]) if 0 <= iy < g.ny and 0 <= ix < g.nx else 0
    return nombres_reg.get(gr["regs"][j - 1]) if j > 0 else None


def piezas_de_ruta(gr, nombres_reg, puntos, min_pasos=8):
    """Piezas por las que pasa una ruta, sin los parpadeos de etiqueta en los vanos (< min_pasos puntos seguidos)."""
    tramos = []
    for p in puntos:
        n = _pieza_en(gr, nombres_reg, p)
        if not n:
            continue
        if tramos and tramos[-1][0] == n:
            tramos[-1][1] += 1
        else:
            tramos.append([n, 1])
    largos = [t for k, t in enumerate(tramos) if t[1] >= min_pasos or k in (0, len(tramos) - 1)]
    salida = []
    for n, _ in largos:
        if not salida or salida[-1] != n:
            salida.append(n)
    return salida


def escenario():
    import aviso
    import caminos
    import estado_mundo as em
    from depto import arbol as ar
    from personas import Gemelo
    from publico import hm3d
    v = _verdad()
    gr = v["grillas"][0]
    g = gr["g"]
    nombres_reg = {p["region"]: p["nombre"] for p in v["piezas"]}
    region_de = {p["nombre"]: p["region"] for p in v["piezas"]}
    j_de = {n: gr["regs"].index(r) + 1 for n, r in region_de.items() if r in gr["regs"]}
    obj = {o["id"]: o for o in v["objetos"]}
    area = {n["id"]: n for n in v["arbol"]["nodos"] if n["tipo"] == "area"}
    ocupado = ~gr["libre"] & ~gr["peligro"]

    def camino(a, b):
        return caminos.distancia_por_piso(g, ocupado, gr["peligro"], a, b)[0]

    def ruta(a, b):
        return caminos.ruta_por_piso(g, ocupado, gr["peligro"], a, b)[0]

    cama = obj["o161"]
    paciente_xy = (cama["centro"][0], cama["centro"][1])
    junto_cama = _libre_cercana(gr, paciente_xy, j_de["dormitorio 1"])
    estar = next(a for a in area.values() if a["pieza"] == "living 1" and a["etiqueta"] == "zona de estar")
    comedor = next(a for a in area.values() if a["pieza"] == "cocina 2" and a["etiqueta"] == "comedor")
    pos = {
        "P2": _libre_cercana(gr, comedor["centro"], j_de["cocina 2"]),
        "P3": _libre_cercana(gr, estar["centro"], j_de["living 1"]),
    }
    pieza1 = gr["libre"] & (gr["reg"] == j_de["pieza 1"])
    iy, ix = np.nonzero(pieza1)
    dea_xy = _libre_cercana(gr, g.centro(float(np.median(ix)), float(np.median(iy))), j_de["pieza 1"])
    dea = {"pos": (dea_xy[0], dea_xy[1], 1.0), "lugar": "pieza 1, colgado en la pared a 1 m del piso"}

    gemelos = {
        "P1": Gemelo("P1", rol="paciente", pos=(paciente_xy[0], paciente_xy[1], ALTURA_CAMA_M), pos_fuente="video",
                     postura="acostado", t_pos=AHORA - 1, estado="sospecha_paro",
                     vitales={"pulso": {"valor": 0, "calidad": 0.9, "t": AHORA - 2}}),
        "P2": Gemelo("P2", rol="ayudante", pos=(*pos["P2"], 1.0), pos_fuente="video", postura="de pie",
                     t_pos=AHORA - 1),
        "P3": Gemelo("P3", rol="ayudante", pos=(*pos["P3"], 1.0), pos_fuente="video", postura="sentado",
                     t_pos=AHORA - 2),
        "P4": Gemelo("P4", rol="ayudante", pos=(-6.0, -6.0, 1.0), pos_fuente="video", postura="de pie",
                     t_pos=AHORA - 180),
    }
    mundo = {"objetos": [{"centro": o["centro"], "nombre": em.espanol(o["clase"]), "dims_m": o["dims_m"],
                          "altura_min_m": o["centro"][2] - o["dims_m"][2] / 2,
                          "altura_max_m": o["centro"][2] + o["dims_m"][2] / 2,
                          "categoria": {1: "suelo", 6: "estructura"}.get(hm3d.categoria(o["clase"]), "otro")}
                         for o in v["objetos"] if o["centro"][2] < 2.4]}
    # el protocolo mide hasta el borde de la cama (donde se puede llegar), no hasta su centro
    destino = (junto_cama[0], junto_cama[1])

    def camino_paciente(a, b):
        a2 = destino if np.hypot(a[0] - paciente_xy[0], a[1] - paciente_xy[1]) < 0.01 else a
        b2 = destino if np.hypot(b[0] - paciente_xy[0], b[1] - paciente_xy[1]) < 0.01 else b
        return camino(a2, b2)

    plan = aviso.planificar(mundo, gemelos, "P1", AHORA, dea=dea, camino=camino_paciente)
    comp, trae = plan["roles"].get("comprime"), plan["roles"].get("trae_dea")
    rutas = {}
    if comp:
        rutas[comp] = ruta(pos[comp], destino)
    if trae:
        rutas[trae] = ruta(pos[trae], dea_xy) + ruta(dea_xy, destino)[1:]
    dist = {p: {"a_P1": round(camino(pos[p], destino), 1), "a_DEA": round(camino(pos[p], dea_xy), 1)}
            for p in pos}
    dist["DEA"] = {"a_P1": round(camino(dea_xy, destino), 1)}
    memoria = ar.memoria(v["arbol"])
    zonas = {z["id"]: z for z in v["zonas"]}
    esc = {
        "escena": ESCENA, "ahora": AHORA, "paciente_xy": paciente_xy, "junto_cama": destino, "pos": pos,
        "dea": {"pos": list(dea["pos"]), "lugar": dea["lugar"], "pieza": "pieza 1"},
        "piezas": {p: _pieza_en(gr, nombres_reg, xy) for p, xy in pos.items()},
        "plan": {k: plan[k] for k in ("meta", "roles", "tiempos_s", "relajaciones", "instrucciones")},
        "avisos": [a["texto"] for a in plan["avisos"]],
        "rutas": {k: [list(map(float, p)) for p in r] for k, r in rutas.items()},
        "rutas_piezas": {k: piezas_de_ruta(gr, nombres_reg, r) for k, r in rutas.items()},
        "distancias_m": dist,
        "lugar_paciente": aviso.lugar_paciente(mundo, gemelos["P1"], AHORA),
        "zonas": {k: {c: z[c] for c in ("id", "pieza", "planta", "centro", "largo_m", "ancho_m", "espacio_justo")
                      if c in z} for k, z in zonas.items()},
        "memoria": memoria,
    }
    esc["hechos"] = hechos(esc)
    return esc


def hechos(esc):
    """Lo que el orquestador sabe del momento, en texto: lo produce el código, no el LLM."""
    p, d, plan = esc["piezas"], esc["distancias_m"], esc["plan"]
    roles = plan["roles"]
    lineas = [
        "t = 0 s. Reloj de P1: pérdida de pulso (calidad 0,9). Cámara: P1 " + esc["lugar_paciente"]
        + ", en la pieza dormitorio 1.",
        f"P2: en {p['P2']}, posición de hace 1 s, de pie. A {d['P2']['a_P1']} m de P1 y a {d['P2']['a_DEA']} m del "
        "DEA, caminando por el piso.",
        f"P3: en {p['P3']}, posición de hace 2 s, sentado. A {d['P3']['a_P1']} m de P1 y a {d['P3']['a_DEA']} m del "
        "DEA, caminando por el piso.",
        "P4: última posición de hace 180 s, en la planta 1. Posición vieja: el protocolo no le asigna rol.",
        f"DEA: en {esc['dea']['lugar']}. A {d['DEA']['a_P1']} m de P1 por el piso.",
        f"Protocolo fijo (código, ya ejecutado): meta {plan['meta']}; comprime {roles.get('comprime')}, trae el DEA "
        f"{roles.get('trae_dea')}"
        + (f", releva {roles['releva']}" if roles.get("releva") else "") + ". Tiempos estimados: "
        + ", ".join(f"{k.replace('_', ' ')} {v:.0f} s" for k, v in plan["tiempos_s"].items()) + ".",
        "Instrucciones ya dichas por el protocolo:",
    ] + [f"  {i['texto']}" for i in plan["instrucciones"]] + [
        "Avisos automáticos ya enviados: Notife a los colaboradores, contactos y evento a NOVA.",
    ]
    return "\n".join(lineas)


def prompt(esc):
    return (f"{SISTEMA}\n\n=== MEMORIA DEL GRAFO DEL MUNDO ===\n{esc['memoria']}\n=== FIN DE LA MEMORIA ===\n\n"
            f"=== HECHOS DEL MOMENTO ===\n{esc['hechos']}\n=== FIN DE LOS HECHOS ===\n\n"
            "Decide como orquestador. Termina con un JSON con este formato: " + FORMATO)


def guardar_escenario():
    esc = escenario()
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "escenario.json").write_text(json.dumps(esc, indent=1, ensure_ascii=False), encoding="utf-8")
    (SALIDA / "prompt.txt").write_text(prompt(esc), encoding="utf-8")
    return esc


def kaggle():
    import correr
    import multivista
    from orquestador import linea_base as lb
    esc = json.loads((SALIDA / "escenario.json").read_text(encoding="utf-8"))
    banco = [{"id": "demo:1", "casa": "hm3d_00861", "texto": "@", "formato": "@"}]
    script = lb.generar_script(banco, {"hm3d_00861": prompt(esc)}, plantilla="@@MEMORIA@@",
                               modos=[["pensar", True, "medium", 12000, 1.0, 0.95],
                                      ["sin_pensar", False, "low", 3000, 0.7, 0.8]])
    d = CACHE / "kernel"
    d.mkdir(parents=True, exist_ok=True)
    (d / "demo.py").write_text(script, encoding="utf-8")
    meta = dict(id=f"{correr.USUARIO}/{SLUG}", title=SLUG, code_file="demo.py", language="python",
                kernel_type="script", is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True,
                dataset_sources=[], competition_sources=[], kernel_sources=[lb.SERVIDOR_LLAMA], model_sources=[])
    (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    r = multivista.kaggle("kernels", "push", "-p", str(d), "--accelerator", "NvidiaTeslaT4")
    print(r.stdout.strip(), r.stderr.strip()[-500:])
    if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
        sys.exit("no se pudo subir el kernel")
    ok = correr.esperar(max_min=90, slug=SLUG)
    destino = correr.bajar("demo_orquestador", slug=SLUG)
    if not ok:
        correr.mostrar_log(destino)
        sys.exit("el kernel no terminó bien")
    return destino


def _vecinas(memoria_g):
    from depto import arbol as ar
    return ar._vecinas(memoria_g)


def validar(esc, respuesta, arbol_g):
    """Revisión en código de lo que propone el Qwen. Cada chequeo: (estado, texto) con estado ok | aviso | rechazo."""
    from orquestador import banco_grafo as bg
    d = bg.extraer_json(respuesta)
    if d is None:
        return [("rechazo", "La respuesta no trae JSON: sigue solo el protocolo.")], None
    out = []
    vec = {bg.norm(k): {bg.norm(x) for x in v} for k, v in _vecinas(arbol_g).items()}
    lugar = d.get("lugar_rcp") or {}
    accion, zona = bg.norm(lugar.get("accion", "")), str(lugar.get("zona", "ninguna")).strip().lower()
    sobre_cama = "sobre algo" in esc["lugar_paciente"]
    if accion not in ("quedarse", "bajar_al_piso", "trasladar"):
        out.append(("rechazo", f"Acción «{lugar.get('accion')}» desconocida."))
    elif accion == "quedarse" and sobre_cama:
        out.append(("rechazo", "Quedarse sobre la cama: la RCP pide superficie firme. Se mantiene «bájenlo al piso» "
                               "del protocolo."))
    else:
        out.append(("ok", f"Acción «{accion}» compatible con un paciente "
                          + ("sobre la cama." if sobre_cama else "en el piso.")))
    z = esc["zonas"].get(zona)
    if zona not in ("ninguna", "") and z is None:
        out.append(("rechazo", f"La zona «{zona}» no existe en la memoria."))
    elif z is not None:
        if z["planta"] != 0:
            out.append(("rechazo", f"{zona} está en la planta {z['planta']}: no hay conexión observada."))
        elif accion == "trasladar" and z["pieza"] != "dormitorio 1":
            out.append(("aviso", f"Trasladar a {zona} ({z['pieza']}) implica cargar al paciente entre piezas y "
                                 "pausar compresiones."))
        elif z["pieza"] == "dormitorio 1":
            out.append(("ok" if not z.get("espacio_justo") else "aviso",
                        f"{zona} está en el mismo dormitorio, {z['largo_m']:.2f} × {z['ancho_m']:.2f} m".replace(".", ",")
                        + (" (espacio justo, bajo el mínimo de 2,00 × 1,30 m: cabe un rescatista, no dos con el DEA "
                           "al lado)." if z.get("espacio_justo") else ".")))
    r = [bg.norm(x) for x in d.get("ruta_dea") or []]
    trae = esc["plan"]["roles"].get("trae_dea")
    esperado = [bg.norm(x) for x in esc["rutas_piezas"].get(trae, [])]
    if not r:
        out.append(("aviso", "No propuso ruta para el DEA: vale la del protocolo."))
    elif any(b not in vec.get(a, set()) for a, b in zip(r, r[1:])):
        malos = [f"{a}→{b}" for a, b in zip(r, r[1:]) if b not in vec.get(a, set())]
        out.append(("rechazo", f"Ruta del DEA con pasos sin conexión observada: {', '.join(malos)}."))
    elif r[0] != esperado[0] or r[-1] != esperado[-1] or bg.norm(esc["dea"]["pieza"]) not in r:
        out.append(("aviso", "La ruta del DEA no parte donde está quien lo trae, no pasa por el DEA o no termina "
                             "en el dormitorio 1."))
    else:
        out.append(("ok", f"Ruta del DEA válida: {' → '.join(d['ruta_dea'])} "
                          f"({'la misma' if r == esperado else 'distinta a la'} del camino más corto por el piso)."))
    para = {str(m.get("para")) for m in d.get("mensajes") or []}
    if "P4" in para:
        out.append(("rechazo", "Mensaje a P4, cuya posición es de hace 180 s: no se le asigna nada."))
    roles = set(esc["plan"]["roles"].values())
    if para and not para <= roles | {"P1", "todos"}:
        out.append(("aviso", f"Mensajes a personas sin rol: {sorted(para - roles)}."))
    elif para:
        out.append(("ok", f"Mensajes para {', '.join(sorted(para))}, todos con rol del protocolo."))
    return out, d


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m orquestador.demo")
    ap.add_argument("accion", choices=["escenario", "kaggle", "validar"])
    a = ap.parse_args(argv)
    if a.accion == "escenario":
        esc = guardar_escenario()
        print(esc["hechos"])
        print("rutas por piezas:", esc["rutas_piezas"])
    elif a.accion == "kaggle":
        kaggle()
    else:
        esc = json.loads((SALIDA / "escenario.json").read_text(encoding="utf-8"))
        g = _verdad()["arbol"]
        for l in (SALIDA / "respuestas.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            checks, d = validar(esc, r["respuesta"], g)
            print(f"\n== {r['modo']}: {r['segundos']} s, {r['tokens_salida']} tokens")
            print(json.dumps(d, indent=1, ensure_ascii=False))
            for e, t in checks:
                print(f"  [{e}] {t}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
