"""Banco verificable de decisiones sobre el grafo del mundo: el código calcula la respuesta, sin LLM juez.

    python -m orquestador.banco_grafo resultados/hm3d_00861/arbol_mundo.json --casa hm3d_00861

Cada pregunta trae su respuesta aceptada (gold). La entrada del modelo es la memoria del árbol (depto.arbol.memoria)
más la pregunta, y la salida es un JSON. Tipos:
- zona_rcp: alguien colapsó en la pieza P; ¿a qué zona de RCP lo llevas? Se aceptan las zonas al menor número de
  saltos por «conecta_con» (subgrafo_rcp), o «ninguna» si no hay ruta observada.
- ruta: piezas desde P hasta la zona z; vale cualquier camino de piezas conectadas de largo mínimo.
- pieza_de_objeto: en qué pieza está el objeto de clase única c.
- contar: cuántos objetos de clase c hay en la planta n.
- junto_a: junto a qué área queda la zona z («ninguna» si no hay).
- planta: en qué planta está la pieza P.
Sale banco.jsonl (una pregunta por línea) y memoria.txt en resultados/banco_grafo/<casa>/.
"""
import argparse
import json
import random
import re
import sys
import unicodedata
from collections import Counter, deque
from pathlib import Path

from depto import arbol as ar

FORMATOS = {
    "zona_rcp": '{"zona": "<id de la zona, p. ej. z3, o ninguna>"}',
    "ruta": '{"piezas": ["<pieza de partida>", "...", "<pieza de la zona>"]}',
    "pieza_de_objeto": '{"pieza": "<nombre de la pieza>"}',
    "contar": '{"n": <entero>}',
    "junto_a": '{"area": "<etiqueta del área, p. ej. zona de estar, o ninguna>"}',
    "planta": '{"planta": <número de planta>}',
}
SISTEMA = ("Eres el orquestador de un sistema que guía una RCP. Tienes la memoria del grafo del mundo de una casa "
           "(plantas, piezas, áreas, objetos y zonas posibles de RCP). Responde solo con lo que dice la memoria; "
           "si no está, dilo con «ninguna». Termina tu respuesta con un único objeto JSON con el formato pedido.")


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def _info(g):
    nodo = {n["id"]: n for n in g["nodos"]}
    piezas = {n["nombre"]: n for n in g["nodos"] if n["tipo"] == "pieza"}
    vec = ar._vecinas(g)
    zonas = [n for n in g["nodos"] if n["tipo"] == "zona_rcp"]
    objetos = [n for n in g["nodos"] if n["tipo"] == "objeto"]
    junto = {e["de"]: nodo[e["a"]]["etiqueta"] for e in g["aristas"] if e["rel"] == "junto a"
             and nodo.get(e["de"], {}).get("tipo") == "zona_rcp"}
    return nodo, piezas, vec, zonas, objetos, junto


def _saltos(vec, origen):
    dist = {origen: 0}
    cola = deque([origen])
    while cola:
        p = cola.popleft()
        for q in vec.get(p, []):
            if q not in dist:
                dist[q] = dist[p] + 1
                cola.append(q)
    return dist


def generar(g, casa, max_por_tipo=40, semilla=0):
    """Todas las preguntas candidatas por tipo; si pasan de `max_por_tipo` se muestrean con semilla (las rutas,
    estratificadas por número de saltos). Cada pregunta trae `trivial`: una respuesta sin entender, para comparar."""
    nodo, piezas, vec, zonas, objetos, junto = _info(g)
    planta_de = {p: n["planta"] for p, n in piezas.items()}
    zonas_de = {}
    for z in zonas:
        zonas_de.setdefault(z["pieza"], []).append(z["id"])
    cand = {t: [] for t in FORMATOS}  # tipo -> [(texto, gold, trivial, estrato)]

    for p in sorted(piezas):
        dist = _saltos(vec, p)
        s = ar.subgrafo_rcp(g, p)
        aceptadas = sorted(z["id"] for z in s["zonas"]) or ["ninguna"]
        propia = sorted(zonas_de.get(p, []))
        cand["zona_rcp"].append((f"Una persona colapsó en la pieza «{p}». ¿A qué zona de RCP la llevas? Elige la "
                                 "que queda a menos piezas de distancia.",
                                 {"pieza": p, "aceptadas": aceptadas,
                                  "saltos": dist.get(s["zonas"][0]["pieza"]) if s["zonas"] else None},
                                 {"zona": propia[0] if propia else "ninguna"}, None))
        for z in sorted(zonas, key=lambda z: z["id"]):
            if z["pieza"] != p and z["pieza"] in dist:
                cand["ruta"].append((f"Desde la pieza «{p}», ¿por qué piezas pasas para llegar a la zona {z['id']}? "
                                     "Usa el camino más corto e incluye la pieza de partida y la de la zona.",
                                     {"pieza": p, "zona": z["id"], "destino": z["pieza"], "saltos": dist[z["pieza"]],
                                      "vecinas": vec},
                                     {"piezas": [p, z["pieza"]]}, dist[z["pieza"]]))
        cand["planta"].append((f"¿En qué planta está la pieza «{p}»?", {"pieza": p, "planta": planta_de[p]},
                               None, None))
    cuenta = Counter(o["clase"] for o in objetos)
    for o in sorted(objetos, key=lambda o: o["id"]):
        if cuenta[o["clase"]] == 1:
            cand["pieza_de_objeto"].append((f"¿En qué pieza está el objeto de clase «{o['clase']}»?",
                                            {"clase": o["clase"], "pieza": o["pieza"]}, None, None))
    por_planta = Counter((o["clase"], planta_de[o["pieza"]]) for o in objetos if o["pieza"] in planta_de)
    for (c, pl), n in sorted(por_planta.items()):
        if 2 <= n <= 8:
            cand["contar"].append((f"¿Cuántos objetos de clase «{c}» hay en la planta {pl}?",
                                   {"clase": c, "planta": pl, "n": n}, None, None))
    for z in sorted(zonas, key=lambda z: z["id"]):
        cand["junto_a"].append((f"¿Junto a qué área queda la zona de RCP {z['id']}?",
                                {"zona": z["id"], "area": junto.get(z["id"], "ninguna")}, None, None))

    mayoria = {"planta": "planta", "pieza_de_objeto": "pieza", "contar": "n", "junto_a": "area"}
    rng = random.Random(f"{casa}:{semilla}")
    salida = []
    for tipo, lista in cand.items():
        if tipo in mayoria and lista:  # trivial = la respuesta más común del tipo
            campo = mayoria[tipo]
            comun = Counter(json.dumps(x[1][campo], ensure_ascii=False) for x in lista).most_common(1)[0][0]
            lista = [(t, gold, {campo: json.loads(comun)}, e) for t, gold, _, e in lista]
        for k, (texto, gold, trivial, _) in enumerate(_muestra(lista, max_por_tipo, rng), 1):
            salida.append({"id": f"{casa}:{tipo}:{k}", "casa": casa, "tipo": tipo, "texto": texto,
                           "formato": FORMATOS[tipo], "gold": gold,
                           "trivial": json.dumps(trivial, ensure_ascii=False)})
    return salida


def _muestra(lista, k, rng):
    """Hasta k elementos en su orden original; con estrato (4.º campo), por turnos entre estratos."""
    if len(lista) <= k:
        return lista
    if lista[0][3] is None:
        return [lista[i] for i in sorted(rng.sample(range(len(lista)), k))]
    grupos = {}
    for i, x in enumerate(lista):
        grupos.setdefault(x[3], []).append(i)
    for idx in grupos.values():
        rng.shuffle(idx)
    elegidos = []
    while len(elegidos) < k:
        for e in sorted(grupos):
            if grupos[e] and len(elegidos) < k:
                elegidos.append(grupos[e].pop())
    return [lista[i] for i in sorted(elegidos)]


def leer_memoria(texto):
    """Lo que un lector puede sacar SOLO del texto: planta de cada pieza, conexiones, objetos y zonas."""
    planta_de, vec, objetos, zonas = {}, {}, [], {}
    planta = pieza = None
    for linea in texto.splitlines():
        m = re.match(r"Planta (-?\d+) \(", linea)
        if m:
            planta = int(m.group(1))
            continue
        m = re.match(r"  Pieza (.+?) \([^()]*m²\)(?:, conecta con (.*)|, sin conexión observada)\.$", linea)
        if m:
            pieza = m.group(1)
            planta_de[pieza] = planta
            vec[pieza] = re.findall(r"\s*(.+?) \([^()]*\)(?:,|$)", m.group(2)) if m.group(2) else []
            continue
        m = re.match(r"    zona RCP (z\d+):", linea)
        if m:
            j = re.search(r", junto a (.+) a -?[\d,]+ m\.$", linea)
            zonas[m.group(1)] = {"pieza": pieza, "junto": j.group(1) if j else "ninguna"}
            continue
        m = re.match(r"    (.+?) en \([-\d,]+; [-\d,]+\): (.*)\.$", linea)
        if m:
            for clase, oid in re.findall(r"(.*?) (o\d+)(?:, |$)", m.group(2)):
                objetos.append({"id": oid, "clase": clase, "pieza": pieza, "planta": planta})
    return {"planta_de": planta_de, "vec": vec, "objetos": objetos, "zonas": zonas}


def oraculo(p, leido):
    """Responde con lo leído del texto (leer_memoria). Si el banco está bien armado, siempre acierta."""
    gold, vec = p["gold"], leido["vec"]
    if p["tipo"] in ("zona_rcp", "ruta"):
        origen = gold["pieza"]
        dist, previo, cola = {origen: 0}, {}, deque([origen])
        while cola:
            a = cola.popleft()
            for b in vec.get(a, []):
                if b not in dist:
                    dist[b], previo[b] = dist[a] + 1, a
                    cola.append(b)
        if p["tipo"] == "zona_rcp":
            alcanzables = [(dist[z["pieza"]], zid) for zid, z in leido["zonas"].items() if z["pieza"] in dist]
            return json.dumps({"zona": min(alcanzables)[1] if alcanzables else "ninguna"})
        camino = [leido["zonas"][gold["zona"]]["pieza"]]
        while camino[-1] != origen:
            camino.append(previo[camino[-1]])
        return json.dumps({"piezas": camino[::-1]}, ensure_ascii=False)
    if p["tipo"] == "pieza_de_objeto":
        return json.dumps({"pieza": next(o["pieza"] for o in leido["objetos"] if o["clase"] == gold["clase"])},
                          ensure_ascii=False)
    if p["tipo"] == "contar":
        return json.dumps({"n": sum(o["clase"] == gold["clase"] and o["planta"] == gold["planta"]
                                    for o in leido["objetos"])})
    if p["tipo"] == "junto_a":
        return json.dumps({"area": leido["zonas"][gold["zona"]]["junto"]}, ensure_ascii=False)
    return json.dumps({"planta": leido["planta_de"][gold["pieza"]]})


def extraer_json(texto):
    """El último objeto JSON completo de la respuesta (el más externo, si hay anidados), sin el bloque <think>."""
    texto = re.sub(r"<think>.*?</think>", " ", str(texto), flags=re.S)
    dec = json.JSONDecoder()
    mejor = None  # (fin, -inicio, objeto)
    for i in (k for k, c in enumerate(texto) if c == "{"):
        try:
            obj, fin = dec.raw_decode(texto, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and (mejor is None or (fin, -i) > mejor[:2]):
            mejor = (fin, -i, obj)
    return mejor[2] if mejor else None


def verificar(p, respuesta):
    """{"ok": bool, "motivo": str}. Las preguntas de ruta traen en su gold las conexiones de su casa."""
    r = extraer_json(respuesta)
    if r is None:
        return {"ok": False, "motivo": "sin JSON"}
    gold, tipo = p["gold"], p["tipo"]
    try:
        if tipo == "zona_rcp":
            ok = norm(r["zona"]) in {norm(a) for a in gold["aceptadas"]}
        elif tipo == "ruta":
            camino = [norm(x) for x in r["piezas"]]
            vec = {norm(k): {norm(x) for x in v} for k, v in gold["vecinas"].items()}
            ok = (len(camino) == gold["saltos"] + 1 and camino[0] == norm(gold["pieza"])
                  and camino[-1] == norm(gold["destino"])
                  and all(b in vec.get(a, set()) for a, b in zip(camino, camino[1:])))
        elif tipo == "pieza_de_objeto":
            ok = norm(r["pieza"]) == norm(gold["pieza"])
        elif tipo == "contar":
            ok = _entero(r["n"]) == gold["n"]
        elif tipo == "junto_a":
            ok = norm(r["area"]) == norm(gold["area"])
        elif tipo == "planta":
            ok = _entero(r["planta"]) == gold["planta"]
        else:
            return {"ok": False, "motivo": f"tipo desconocido {tipo}"}
    except (KeyError, TypeError, ValueError) as e:
        return {"ok": False, "motivo": f"JSON sin el campo pedido ({e!r})"}
    return {"ok": bool(ok), "motivo": "correcta" if ok else "incorrecta"}


def _entero(v):
    """Entero exacto: 3, 3.0 o "3"; nunca 3.9 ni True."""
    if isinstance(v, bool):
        raise ValueError("booleano")
    if isinstance(v, float):
        if not v.is_integer():
            raise ValueError(f"no entero {v}")
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
        return int(v)
    raise ValueError(f"no entero {v!r}")


def prompt(memoria, p):
    return (f"{SISTEMA}\n\n=== MEMORIA DEL GRAFO DEL MUNDO ===\n{memoria}\n=== FIN DE LA MEMORIA ===\n\n"
            f"Pregunta: {p['texto']}\nResponde terminando con un JSON con este formato: {p['formato']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m orquestador.banco_grafo")
    ap.add_argument("arbol")
    ap.add_argument("--casa", required=True)
    ap.add_argument("--max-por-tipo", type=int, default=40)
    a = ap.parse_args(argv)
    g = json.loads(Path(a.arbol).read_text(encoding="utf-8"))
    raiz = Path(__file__).resolve().parent.parent
    sal = raiz / "resultados" / "banco_grafo" / a.casa
    sal.mkdir(parents=True, exist_ok=True)
    ps = generar(g, a.casa, a.max_por_tipo)
    memoria = ar.memoria(g)
    leido = leer_memoria(memoria)
    malas = [p["id"] for p in ps if not verificar(p, oraculo(p, leido))["ok"]]
    if malas:
        sys.exit(f"{len(malas)} preguntas no se pueden responder con el texto: {malas[:10]}")
    with open(sal / "banco.jsonl", "w", encoding="utf-8") as fh:
        for p in ps:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    (sal / "memoria.txt").write_text(memoria, encoding="utf-8")
    print(sal, Counter(p["tipo"] for p in ps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
