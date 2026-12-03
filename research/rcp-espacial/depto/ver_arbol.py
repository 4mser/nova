"""Página local para recorrer el árbol del mundo (casa → planta → pieza → área → objeto, con zonas de RCP).

    python -m depto.ver_arbol resultados/hm3d_00861/arbol_mundo.json --fotos trabajo/hm3d/00861_fotos

Escribe grafo_mundo.html junto al JSON. Con --fotos (renders con instancia.png y _mascaras/), cada objeto enlaza
las fotos donde más se ve. La página usa d3 desde cdnjs; el árbol va embebido.
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np

MIN_PX = 400


def fotos_por_objeto(carpeta):
    from PIL import Image
    salida = {}
    for d in sorted(Path(carpeta).iterdir()):
        f = d / "instancia.png"
        if not f.exists():
            continue
        inst = np.asarray(Image.open(f)).astype(int)
        ids, n = np.unique(inst[inst > 0], return_counts=True)
        for k, c in zip(ids, n):
            if c >= MIN_PX:
                salida.setdefault(f"o{k}", []).append((int(c), d.name))
    return {k: [nom for _, nom in sorted(v, reverse=True)[:4]] for k, v in salida.items()}


def jerarquia(g):
    nodo = {n["id"]: n for n in g["nodos"]}
    hijos = {}
    for e in g["aristas"]:
        if e["rel"] == "en":
            hijos.setdefault(e["a"], []).append(e["de"])
    orden_tipo = {"planta": 0, "pieza": 1, "zona_rcp": 2, "area": 3, "objeto": 4}

    def armar(nid):
        n = nodo[nid]
        hs = sorted(hijos.get(nid, []), key=lambda h: (orden_tipo.get(nodo[h]["tipo"], 9),
                                                          nodo[h].get("nivel", 0), nodo[h].get("nombre", h)))
        return {"id": nid, "children": [armar(h) for h in hs]} if hs else {"id": nid}

    return armar("casa")


PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Grafo del mundo</title>
<style>
:root{--bg:#f6f6f3;--fg:#1d1d1b;--suave:#6b6b66;--linea:#d8d8d2;--panel:#ffffff;--enlace:#b9b9b1;
 --planta:#475569;--pieza:#0f766e;--area:#b45309;--obj:#64748b;--blando:#ea580c;--elevado:#2563eb;--peligro:#dc2626;--zona:#0891b2}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--fg:#ececec;--suave:#a3a3a0;--linea:#2e2e2c;--panel:#1b1b1a;--enlace:#4a4a47;
 --planta:#cbd5e1;--pieza:#2dd4bf;--area:#fbbf24;--obj:#94a3b8;--blando:#fb923c;--elevado:#60a5fa;--peligro:#f87171;--zona:#22d3ee}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{padding:12px 16px;border-bottom:1px solid var(--linea)}h1{font-size:18px;margin:0 0 4px}
.sub{color:var(--suave);font-size:13px}.ley span{display:inline-flex;align-items:center;gap:4px;margin-right:12px}
.ley i{width:10px;height:10px;border-radius:50%;display:inline-block}
.app{display:grid;grid-template-columns:minmax(0,1fr) 340px;height:calc(100vh - 92px)}
@media (max-width:760px){.app{grid-template-columns:1fr;height:auto}#lienzo{height:70vh}}
#lienzo{overflow:auto;border-right:1px solid var(--linea)}svg text{font-size:12px;fill:var(--fg)}
.link{fill:none;stroke:var(--enlace);stroke-width:1.2}.conecta{fill:none;stroke:var(--pieza);stroke-dasharray:4 3;stroke-width:1.4;opacity:.7}
.node circle{stroke-width:2;cursor:pointer}.node text{cursor:pointer}
aside{background:var(--panel);padding:12px 14px;overflow:auto}aside h2{font-size:15px;margin:0 0 6px}
aside table{border-collapse:collapse;width:100%;font-size:12.5px}aside td{border-top:1px solid var(--linea);padding:3px 4px;vertical-align:top}
aside img{width:100%;border-radius:6px;margin-top:6px}input{width:100%;padding:6px 8px;border:1px solid var(--linea);border-radius:6px;background:var(--bg);color:var(--fg)}
button{border:1px solid var(--linea);background:var(--bg);color:var(--fg);border-radius:6px;padding:4px 8px;cursor:pointer;margin:6px 4px 0 0}
pre{white-space:pre-wrap;font-size:12px}
</style></head><body>
<header><h1>__TITULO__</h1><div class="sub">__RESUMEN__</div>
<div class="sub ley"><span><i style="background:var(--planta)"></i>planta</span><span><i style="background:var(--pieza)"></i>pieza</span>
<span><i style="background:var(--area)"></i>área</span><span><i style="background:var(--zona)"></i>zona de RCP</span>
<span><i style="background:var(--blando)"></i>objeto blando</span><span><i style="background:var(--elevado)"></i>firme elevado</span>
<span><i style="background:var(--obj)"></i>otro objeto</span><span>- - - conecta_con</span></div></header>
<div class="app"><div id="lienzo"></div><aside id="panel">
<input id="buscar" placeholder="Buscar nodo (bed, cocina 2, z4, o490…)">
<div><button id="abrirTodo">Abrir todo</button><button id="cerrarObj">Cerrar objetos</button><button id="verTexto">Memoria en texto</button></div>
<div id="detalle"><p class="sub">Toca un nodo para ver sus datos. Las áreas se abren para mostrar sus objetos.</p></div></aside></div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"></script>
<script>
const G = __GRAFO__, ARB = __ARBOL__, FOTOS = __FOTOS__, RUTA_FOTOS = __RUTA__, MEMORIA = __MEMORIA__;
const N = Object.fromEntries(G.nodos.map(n => [n.id, n]));
const conecta = G.aristas.filter(e => e.rel === 'conecta_con'), junto = G.aristas.filter(e => e.rel === 'junto a');
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const BLANDO = /bed|sofa|couch|pillow|cushion|mattress|armchair|duvet/i, ELEV = /table|desk|counter|cabinet|stand|shelf|wardrobe|dresser|drawer|sink|chair|stool|bench|toilet|bathtub|refrigerator|washing|stove|oven/i;
function color(n) {
  if (n.tipo === 'planta' || n.tipo === 'casa') return css('--planta');
  if (n.tipo === 'pieza') return css('--pieza'); if (n.tipo === 'area') return css('--area');
  if (n.tipo === 'zona_rcp') return css('--zona');
  if (/stair/i.test(n.clase)) return css('--peligro');
  if (BLANDO.test(n.clase) && !/bed stand/i.test(n.clase)) return css('--blando');
  return ELEV.test(n.clase) ? css('--elevado') : css('--obj');
}
function rotulo(n) {
  if (n.tipo === 'casa') return n.nombre; if (n.tipo === 'planta') return n.nombre;
  if (n.tipo === 'pieza') return `${n.nombre} · ${n.area_m2 ?? '?'} m²`;
  if (n.tipo === 'area') return `${n.etiqueta} (${n.objetos.length})`;
  if (n.tipo === 'zona_rcp') return `zona RCP ${n.id} · ${m(n.largo_m)} × ${m(n.ancho_m)} m`;
  return `${n.id} ${n.clase}`;
}
const raiz = d3.hierarchy(ARB);
raiz.descendants().forEach(d => { if (N[d.data.id].tipo === 'area') { d._children = d.children; d.children = null; } });
const dx = 22, dy = 210, svg = d3.select('#lienzo').append('svg'), g = svg.append('g').attr('transform', 'translate(20,20)');
const gEnl = g.append('g'), gCon = g.append('g'), gNod = g.append('g');
function dibujar() {
  d3.tree().nodeSize([dx, dy])(raiz);
  let x0 = Infinity, x1 = -Infinity; raiz.each(d => { x0 = Math.min(x0, d.x); x1 = Math.max(x1, d.x); });
  const prof = d3.max(raiz.descendants(), d => d.y) + 360;
  svg.attr('width', prof).attr('height', x1 - x0 + 60); g.attr('transform', `translate(20,${30 - x0})`);
  gEnl.selectAll('path').data(raiz.links(), l => l.target.data.id).join('path').attr('class', 'link')
    .attr('d', d3.linkHorizontal().x(d => d.y).y(d => d.x));
  const pos = {}; raiz.descendants().forEach(d => pos[d.data.id] = d);
  gCon.selectAll('path').data(conecta.filter(e => pos[e.de] && pos[e.a])).join('path').attr('class', 'conecta')
    .attr('d', e => { const a = pos[e.de], b = pos[e.a], m = Math.max(a.y, b.y) + 150 + Math.abs(a.x - b.x) * .15;
      return `M${a.y},${a.x} C${m},${a.x} ${m},${b.x} ${b.y},${b.x}`; });
  const nodos = gNod.selectAll('g.node').data(raiz.descendants(), d => d.data.id).join(e => {
    const s = e.append('g').attr('class', 'node'); s.append('circle').attr('r', 5); s.append('text').attr('dy', '0.32em').attr('x', 9);
    s.on('click', (ev, d) => { if (d.children) { d._children = d.children; d.children = null; } else if (d._children) { d.children = d._children; d._children = null; } detalle(d.data.id); dibujar(); });
    return s; });
  nodos.attr('transform', d => `translate(${d.y},${d.x})`);
  nodos.select('circle').attr('fill', d => d._children ? color(N[d.data.id]) : css('--bg')).attr('stroke', d => color(N[d.data.id]));
  nodos.select('text').text(d => rotulo(N[d.data.id])).attr('font-weight', d => ['planta', 'pieza'].includes(N[d.data.id].tipo) ? 600 : 400);
}
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const m = v => typeof v === 'number' ? v.toFixed(2).replace('.', ',') : v;
function detalle(id) {
  const n = N[id]; const f = []; const fila = (a, b) => f.push(`<tr><td>${a}</td><td>${b}</td></tr>`);
  fila('tipo', n.tipo);
  if (n.tipo === 'pieza') { fila('planta', n.planta); fila('área', `${n.area_m2} m² (libre ${n.libre_m2 ?? '?'} m²)`);
    const c = conecta.filter(e => e.de === id || e.a === id).map(e => `${esc(N[e.de === id ? e.a : e.de].nombre)} (${e.por}, ${m(e.ancho_m)} m)`);
    fila('conecta con', c.join('<br>') || 'sin conexión observada'); }
  if (n.tipo === 'area') { fila('pieza', esc(n.pieza)); fila('resumen', esc(n.resumen)); fila('centro', n.centro.map(m).join('; ')); }
  if (n.tipo === 'zona_rcp') { fila('pieza', esc(n.pieza)); fila('medidas', `${m(n.largo_m)} × ${m(n.ancho_m)} m${n.espacio_justo ? ' (espacio justo)' : ''}`);
    fila('centro', n.centro.map(m).join('; ')); const j = junto.find(e => e.de === id);
    fila('junto a', j ? `${esc(N[j.a].etiqueta)} a ${m(j.dist)} m` : '—'); }
  if (n.tipo === 'objeto') { fila('clase', esc(n.clase)); fila('pieza', esc(n.pieza)); fila('área', esc(N[n.area]?.etiqueta ?? '—'));
    fila('centro (m)', n.centro.map(m).join('; ')); fila('medidas (m)', n.dims_m.map(m).join(' × ')); }
  if (n.tipo === 'planta') fila('piso a', `${m(n.z_piso)} m`);
  let imgs = '';
  if (n.tipo === 'objeto' && FOTOS[id]) imgs = `<p class="sub">Fotos donde más se ve (máscara de la verdad):</p>` +
    FOTOS[id].map(p => `<a href="${RUTA_FOTOS}/${p}.jpg" target="_blank"><img loading="lazy" src="${RUTA_FOTOS}/${p}.jpg" alt="${p}"></a>`).join('');
  document.getElementById('detalle').innerHTML = `<h2>${esc(rotulo(n))}</h2><table>${f.join('')}</table>${imgs}`;
}
document.getElementById('buscar').addEventListener('change', ev => {
  const q = ev.target.value.trim().toLowerCase(); if (!q) return;
  const d = raiz.descendants().concat(raiz.descendants().flatMap(x => x._children ? x._children.flatMap(c => c.descendants()) : []))
    .find(d => d.data.id.toLowerCase() === q || rotulo(N[d.data.id]).toLowerCase().includes(q));
  if (!d) return; let p = d.parent; while (p) { if (p._children) { p.children = p._children; p._children = null; } p = p.parent; }
  dibujar(); detalle(d.data.id);
  const s = raiz.descendants().find(x => x.data.id === d.data.id); if (s) document.getElementById('lienzo').scrollTo({ top: s.x - 200 + 30, left: s.y - 200, behavior: 'smooth' });
});
document.getElementById('abrirTodo').onclick = () => { raiz.each(d => { if (d._children) { d.children = d._children; d._children = null; } });
  raiz.descendants().forEach(d => { if (d._children) { d.children = d._children; d._children = null; } }); dibujar(); };
document.getElementById('cerrarObj').onclick = () => { raiz.descendants().forEach(d => { if (N[d.data.id].tipo === 'area' && d.children) { d._children = d.children; d.children = null; } }); dibujar(); };
document.getElementById('verTexto').onclick = () => { document.getElementById('detalle').innerHTML = `<h2>Memoria en texto</h2><pre>${esc(MEMORIA)}</pre>`; };
dibujar();
</script></body></html>"""


def main(argv=None):
    from depto import arbol
    ap = argparse.ArgumentParser(prog="python -m depto.ver_arbol")
    ap.add_argument("json")
    ap.add_argument("--fotos")
    ap.add_argument("--titulo", default="Grafo del mundo")
    a = ap.parse_args(argv)
    ruta = Path(a.json)
    g = json.loads(ruta.read_text(encoding="utf-8"))
    fotos, rel = {}, ""
    if a.fotos:
        fotos = fotos_por_objeto(a.fotos)
        rel = os.path.relpath(Path(a.fotos) / "_mascaras", ruta.parent).replace("\\", "/")
    r = g["resumen"]
    resumen = (f"{r['plantas']} plantas · {r['piezas']} piezas · {r['areas']} áreas · {r['objetos']} objetos · "
               f"{r['zonas_rcp']} zonas posibles de RCP. Árbol al estilo INHerit-SG; áreas nombradas por regla, sin LLM.")
    html = (PAGINA.replace("__TITULO__", a.titulo).replace("__RESUMEN__", resumen)
            .replace("__GRAFO__", json.dumps(g, ensure_ascii=False, default=float))
            .replace("__ARBOL__", json.dumps(jerarquia(g)))
            .replace("__FOTOS__", json.dumps(fotos)).replace("__RUTA__", json.dumps(rel))
            .replace("__MEMORIA__", json.dumps(arbol.memoria(g), ensure_ascii=False)))
    salida = ruta.parent / "grafo_mundo.html"
    salida.write_text(html, encoding="utf-8")
    print(salida, len(fotos), "objetos con fotos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
