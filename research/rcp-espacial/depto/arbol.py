"""Árbol del mundo al estilo de INHerit-SG (arXiv 2602.12971), sin redes ni LLM.

Jerarquía (aristas «en», un solo padre por nodo): casa → planta → pieza → área → objeto, y la zona de RCP
cuelga de su pieza. Dentro de un nivel: «conecta_con» entre piezas (puerta o vano) y «junto a» de cada zona de RCP
al área más cercana de su pieza; las relaciones entre objetos («sobre», «junto a») las agrega quien arma el grafo.

Del paper se toma la estructura, no los modelos:
- Áreas: los objetos cercanos de una pieza se agrupan (enlace simple, huellas a ≤ AGRUPAR_M) y el área toma su
  nombre de una REGLA sobre las clases de sus miembros (en el paper lo pone un LLM). La estructura (muros, piso,
  techo, puertas, ventanas) no es miembro de un área: las puertas ya están en «conecta_con».
- Memoria en lenguaje: el árbol pasado a texto, en orden planta → pieza → área → objeto, con las zonas de RCP. Es
  lo que leería el orquestador; aquí se arma con plantillas, sin modelo de lenguaje.
- Recuperación (como EmbodiedRAG, arXiv 2410.23968): en vez de entregar el grafo entero se entrega el subgrafo de la
  tarea. Para RCP: las zonas de la pieza y, si no hay, las de las piezas vecinas por «conecta_con», con el camino.
"""
import math
import re
from collections import deque

AGRUPAR_M = 1.0          # m entre huellas para quedar en la misma área
JUNTO_ZONA_M = 1.5       # m del borde de la zona de RCP a la huella del área para «junto a»

ESTRUCTURA = ("wall", "floor", "ceiling", "door", "window", "frame", "column", "beam", "railing", "shutter",
              "curtain", "blind", "rug", "mat", "baseboard", "molding", "unknown", "windowpane", "screen door")

# (etiqueta, claves, excluidas), en orden de prioridad: el primer que calza nombra el área
REGLAS = [
    ("escalera", ("stair", "stairs", "staircase", "step", "steps"), ("railing",)),
    ("zona de dormir", ("bed", "mattress", "crib"), ("bed stand", "bedside", "bed table", "bedspread")),
    ("zona de lavado", ("toilet", "shower", "bathtub", "bath", "washbasin", "bidet", "washing machine"),
     ("bath towel", "toilet paper", "toilet brush")),
    ("zona de cocina", ("refrigerator", "fridge", "stove", "oven", "cooktop", "kitchen", "microwave",
                        "dishwasher"), ()),
    ("zona de estar", ("sofa", "couch", "armchair", "coffee table", "tv", "television", "fireplace"), ()),
    ("zona de trabajo", ("desk", "office chair", "computer", "monitor", "laptop"), ()),
    ("guardado", ("wardrobe", "closet", "cabinet", "chest of drawers", "dresser", "shelf", "bookcase",
                  "shelving"), ()),
]
MESAS = (("table", "dining table"), ("coffee table", "side table", "small table", "bedside", "night", "bed stand"))
SILLAS = (("chair", "stool"), ("armchair", "office chair"))


def _calza(nombre, claves, excluidas=()):
    n = nombre.lower()
    if any(e in n for e in excluidas):
        return False
    return any(re.search(r"\b" + re.escape(k) + r"\b", n) for k in claves)


def es_estructura(clase):
    return _calza(clase, ESTRUCTURA)


def _huella(o):
    c, d = o["centro"], o.get("dims_m") or [0.3, 0.3, 0.3]
    return (c[0] - d[0] / 2, c[1] - d[1] / 2, c[0] + d[0] / 2, c[1] + d[1] / 2)


def _gap(a, b):
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def etiqueta_area(clases):
    for etiqueta, claves, excl in REGLAS[:3]:
        if any(_calza(c, claves, excl) for c in clases):
            return etiqueta
    if any(_calza(c, *MESAS) for c in clases) and sum(_calza(c, *SILLAS) for c in clases) >= 2:
        return "comedor"
    for etiqueta, claves, excl in REGLAS[3:]:
        if any(_calza(c, claves, excl) for c in clases):
            return etiqueta
    return "zona general"


def areas(objetos, agrupar_m=AGRUPAR_M):
    """Áreas funcionales de UNA pieza: [{etiqueta, objetos (ids), centro, huella, resumen}]."""
    obs = sorted((o for o in objetos if not es_estructura(o["clase"])), key=lambda o: o["id"])
    huellas = [_huella(o) for o in obs]
    padre = list(range(len(obs)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    for i in range(len(obs)):
        for j in range(i + 1, len(obs)):
            if _gap(huellas[i], huellas[j]) <= agrupar_m:
                padre[raiz(j)] = raiz(i)
    grupos = {}
    for i in range(len(obs)):
        grupos.setdefault(raiz(i), []).append(i)
    salida = []
    for miembros in sorted(grupos.values(), key=lambda g: obs[g[0]]["id"]):
        clases = [obs[i]["clase"] for i in miembros]
        h = [huellas[i] for i in miembros]
        hu = [min(x[0] for x in h), min(x[1] for x in h), max(x[2] for x in h), max(x[3] for x in h)]
        cuenta = {}
        for c in clases:
            cuenta[c] = cuenta.get(c, 0) + 1
        etiqueta = etiqueta_area(clases)
        resumen = f"{etiqueta} con " + ", ".join(f"{n} {c}" if n > 1 else c for c, n in
                                                  sorted(cuenta.items(), key=lambda t: (-t[1], t[0]))[:8])
        salida.append({"etiqueta": etiqueta, "objetos": [obs[i]["id"] for i in miembros],
                       "centro": [round((hu[0] + hu[2]) / 2, 2), round((hu[1] + hu[3]) / 2, 2)],
                       "huella": [round(v, 2) for v in hu], "resumen": resumen})
    return salida


def arbol(objetos, piezas, plantas, zonas, conexiones, nombre="casa"):
    """Grafo {nodos, aristas, resumen}. objetos: {id, clase, centro, dims_m, pieza (nombre o None)};
    piezas: {nombre, planta, area_m2}; plantas: {nivel, z_piso}; zonas: {id, pieza, centro, esquinas, largo_m,
    ancho_m, ...}; conexiones: {a, b, por, ancho_m}."""
    nodos = [{"id": "casa", "tipo": "casa", "nombre": nombre}]
    aristas = []
    for p in sorted(plantas, key=lambda p: p["nivel"]):
        nodos.append({"id": f"planta{p['nivel']}", "tipo": "planta", "nombre": f"planta {p['nivel']}", **p})
        aristas.append({"de": f"planta{p['nivel']}", "a": "casa", "rel": "en"})
    nombres_pieza = set()
    for p in sorted(piezas, key=lambda p: (p["planta"], p["nombre"])):
        nombres_pieza.add(p["nombre"])
        nodos.append({"id": f"p:{p['nombre']}", "tipo": "pieza", **p})
        aristas.append({"de": f"p:{p['nombre']}", "a": f"planta{p['planta']}", "rel": "en"})
    fuera, estructura = [], 0
    areas_de = {}
    for p in sorted(nombres_pieza):
        miembros = [o for o in objetos if o.get("pieza") == p]
        estructura += sum(es_estructura(o["clase"]) for o in miembros)
        por_id = {o["id"]: o for o in miembros}
        for k, a in enumerate(areas(miembros)):
            aid = f"a:{p}:{k + 1}"
            a = {"id": aid, "tipo": "area", "nombre": f"{a['etiqueta']} ({p})", "pieza": p, **a}
            nodos.append(a)
            aristas.append({"de": aid, "a": f"p:{p}", "rel": "en"})
            areas_de.setdefault(p, []).append(a)
            for oid in a["objetos"]:
                o = por_id[oid]
                nodos.append({"tipo": "objeto", **{k2: o[k2] for k2 in o if k2 != "tipo"}, "area": aid})
                aristas.append({"de": oid, "a": aid, "rel": "en"})
    fuera = [o["id"] for o in objetos if o.get("pieza") not in nombres_pieza and not es_estructura(o["clase"])]
    for z in zonas:
        if z.get("pieza") not in nombres_pieza:
            continue
        nodos.append({"tipo": "zona_rcp", "nombre": f"zona RCP {z['id']}", **z})
        aristas.append({"de": z["id"], "a": f"p:{z['pieza']}", "rel": "en"})
        e = z.get("esquinas") or [z["centro"]]
        caja_z = (min(p[0] for p in e), min(p[1] for p in e), max(p[0] for p in e), max(p[1] for p in e))
        cerca = sorted((_gap(caja_z, a["huella"]), a["id"]) for a in areas_de.get(z["pieza"], []))
        if cerca and cerca[0][0] <= JUNTO_ZONA_M:
            aristas.append({"de": z["id"], "a": cerca[0][1], "rel": "junto a", "dist": round(cerca[0][0], 2)})
    for c in conexiones:
        if c["a"] in nombres_pieza and c["b"] in nombres_pieza:
            aristas.append({"de": f"p:{c['a']}", "a": f"p:{c['b']}", "rel": "conecta_con",
                            **{k: c[k] for k in c if k not in ("a", "b")}})
    resumen = {"plantas": len(plantas), "piezas": len(nombres_pieza),
               "areas": sum(len(v) for v in areas_de.values()),
               "objetos": sum(1 for n in nodos if n["tipo"] == "objeto"), "estructura_fuera_del_arbol": estructura,
               "objetos_sin_pieza": fuera, "zonas_rcp": sum(1 for n in nodos if n["tipo"] == "zona_rcp")}
    return {"nodos": nodos, "aristas": aristas, "resumen": resumen}


def _vecinas(g):
    v = {}
    for e in g["aristas"]:
        if e["rel"] == "conecta_con":
            a, b = e["de"][2:], e["a"][2:]
            v.setdefault(a, []).append(b)
            v.setdefault(b, []).append(a)
    return {k: sorted(x) for k, x in v.items()}


def _hijos(g):
    h = {}
    for e in g["aristas"]:
        if e["rel"] == "en":
            h.setdefault(e["a"], []).append(e["de"])
    return h


def _m(v):
    return f"{v:.2f}".replace(".", ",") if isinstance(v, (int, float)) else "?"


def memoria(g):
    """El árbol en texto (español), en el orden del árbol."""
    nodo = {n["id"]: n for n in g["nodos"]}
    hijos = _hijos(g)
    vec = _vecinas(g)
    por = {}
    for e in g["aristas"]:
        if e["rel"] == "conecta_con":
            por[(e["de"][2:], e["a"][2:])] = por[(e["a"][2:], e["de"][2:])] = e
    junto = {e["de"]: e for e in g["aristas"] if e["rel"] == "junto a" and nodo.get(e["de"], {}).get("tipo")
             == "zona_rcp"}
    r = g["resumen"]
    lineas = [f"Casa {nodo['casa'].get('nombre', '')}: {r['plantas']} plantas, {r['piezas']} piezas, "
              f"{r['areas']} áreas, {r['objetos']} objetos y {r['zonas_rcp']} zonas posibles de RCP."]
    for pid in sorted(hijos.get("casa", []), key=lambda i: nodo[i]["nivel"]):
        pl = nodo[pid]
        piezas = sorted(hijos.get(pid, []), key=lambda i: nodo[i]["nombre"])
        lineas.append(f"Planta {pl['nivel']} (piso a {_m(pl.get('z_piso'))} m): "
                      + ", ".join(nodo[i]["nombre"] for i in piezas) + ".")
        for qid in piezas:
            q = nodo[qid]
            con = [f"{b} ({por[(q['nombre'], b)].get('por', 'vano')}"
                   + (f", {_m(por[(q['nombre'], b)]['ancho_m'])} m)" if por[(q['nombre'], b)].get('ancho_m')
                      else ")") for b in vec.get(q["nombre"], [])]
            lineas.append(f"  Pieza {q['nombre']} ({_m(q.get('area_m2'))} m²)"
                          + (f", conecta con {', '.join(con)}" if con else ", sin conexión observada") + ".")
            hs = hijos.get(qid, [])
            for aid in sorted((h for h in hs if nodo[h]["tipo"] == "area"), key=lambda i: nodo[i]["id"]):
                a = nodo[aid]
                objs = ", ".join(f"{nodo[o]['clase']} {o}" for o in sorted(hijos.get(aid, [])))
                lineas.append(f"    {a['etiqueta']} en ({_m(a['centro'][0])}; {_m(a['centro'][1])}): {objs}.")
            for zid in sorted(h for h in hs if nodo[h]["tipo"] == "zona_rcp"):
                z = nodo[zid]
                j = junto.get(zid)
                lineas.append(f"    zona RCP {zid}: {_m(z['largo_m'])} × {_m(z['ancho_m'])} m en "
                              f"({_m(z['centro'][0])}; {_m(z['centro'][1])})"
                              + (" (espacio justo)" if z.get("espacio_justo") else "")
                              + (f", junto a {nodo[j['a']]['etiqueta']} a {_m(j['dist'])} m" if j else "") + ".")
    return "\n".join(lineas)


def subgrafo_rcp(g, pieza):
    """Zonas de RCP para quien está en `pieza`: las de la pieza; si no hay, las de las piezas más cercanas por
    «conecta_con» (en saltos), con el camino de piezas. Nunca cruza a otra planta sin una conexión observada."""
    nodo = {n["id"]: n for n in g["nodos"]}
    zonas_de = {}
    for n in g["nodos"]:
        if n["tipo"] == "zona_rcp":
            zonas_de.setdefault(n["pieza"], []).append(n)
    vec = _vecinas(g)
    visto = {pieza: [pieza]}
    cola = deque([pieza])
    nivel = {pieza: 0}
    mejor = None
    salida = []
    while cola:
        p = cola.popleft()
        if mejor is not None and nivel[p] > mejor:
            break
        if zonas_de.get(p):
            mejor = nivel[p]
            for z in sorted(zonas_de[p], key=lambda z: z["id"]):
                salida.append({"id": z["id"], "pieza": p, "via": visto[p], "centro": z["centro"],
                               "esquinas": z.get("esquinas"), "espacio_justo": z.get("espacio_justo")})
        for q in vec.get(p, []):
            if q not in visto:
                visto[q] = visto[p] + [q]
                nivel[q] = nivel[p] + 1
                cola.append(q)
    ancestros = []
    actual = f"p:{pieza}"
    padres = {e["de"]: e["a"] for e in g["aristas"] if e["rel"] == "en"}
    while actual in padres:
        actual = padres[actual]
        ancestros.append(actual)
    return {"pieza": pieza, "existe": f"p:{pieza}" in nodo, "ancestros": ancestros, "zonas": salida}
