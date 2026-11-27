"""Página local de la demo: el video y, completo y sin editar, lo que pensó y respondió el Qwen en cada modo.

    python -m orquestador.pagina_demo      # resultados/demo_orquestador/demo.html (junto a demo_orquestador.mp4)
"""
import html
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

COLOR = {"ok": "var(--ok)", "aviso": "var(--aviso)", "rechazo": "var(--rechazo)"}


def _e(x):
    return html.escape(str(x))


def _num(x, d=0):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def bloque_modo(nombre, r, checks, dec, roles, lectura_s, notas=()):
    frio = r["segundos"] + (lectura_s if (r.get("tokens_cache") or 0) > 0 else 0)
    latencia = (f"{_num(r['segundos'], 1)} s" if frio == r["segundos"] else
                f"≈ {_num(frio)} s en frío ({_num(r['segundos'], 1)} s con el prompt ya leído)")
    lugar = (dec or {}).get("lugar_rcp") or {}
    filas_m = "".join(
        f"<li class='{'bloq' if m.get('para') not in roles else ''}'><b>{_e(m.get('para'))}</b>: {_e(m.get('texto'))}"
        + (" <span class='etq'>bloqueado por el código</span>" if m.get("para") not in roles else "") + "</li>"
        for m in (dec or {}).get("mensajes") or [])
    filas_c = "".join(f"<li><span class='punto' style='background:{COLOR[e]}'></span><b>{e}</b> · {_e(t)}</li>"
                      for e, t in checks)
    riesgos = "".join(f"<li>{_e(x)}</li>" for x in (dec or {}).get("riesgos") or [])
    razon = (r.get("razonamiento") or "").strip()
    return f"""
<section class="modo">
  <h2>{_e(nombre)}</h2>
  <div class="cifras">
    <div><span>Latencia</span><b>{latencia}</b></div>
    <div><span>Tokens de salida</span><b>{_num(r.get('tokens_salida') or 0)}</b></div>
    <div><span>Velocidad</span><b>{_num(r.get('tok_s') or 0, 1)} tok/s</b></div>
    <div><span>Terminó por</span><b>{'tope de tokens' if r.get('fin') == 'length' else 'respuesta completa'}</b></div>
  </div>
  <h3>Decisión</h3>
  <p><b>Lugar:</b> {_e(str(lugar.get('accion', '?')).replace('_', ' '))} · zona {_e(lugar.get('zona', '?'))} — {_e(lugar.get('motivo', ''))}</p>
  <p><b>Ruta del DEA:</b> {_e(' → '.join((dec or {}).get('ruta_dea') or ['(no propuso)']))}</p>
  <h3>Mensajes propuestos</h3><ul class="lista">{filas_m or '<li>(ninguno)</li>'}</ul>
  <h3>Riesgos que señaló</h3><ul class="lista">{riesgos or '<li>(ninguno)</li>'}</ul>
  <h3>Revisión del código antes de mostrar nada</h3><ul class="lista checks">{filas_c}</ul>
  {('<h3>Lo que la revisión del código no ve (revisión humana)</h3><ul class="lista">' + ''.join(f'<li>{_e(n)}</li>' for n in notas) + '</ul>') if notas else ''}
  <details {'open' if razon else ''}><summary>{f'Razonamiento completo, sin editar ({_num(len(razon))} caracteres)' if razon else 'Razonamiento: este modo no razona aparte, responde directo'}</summary>
    <pre>{_e(razon) if razon else '(este modo no piensa: responde directo)'}</pre></details>
  <details><summary>Respuesta completa, sin editar</summary><pre>{_e((r.get('respuesta') or '').strip())}</pre></details>
</section>"""


def generar():
    from orquestador import demo, video_demo as vd
    esc, v, resp = vd.cargar()
    roles = set(esc["plan"]["roles"].values())
    r = resp["pensar"]
    checks, dec = demo.validar(esc, r["respuesta"], v["arbol"])
    tl = vd.linea_de_tiempo(esc, r, checks)
    notas_f = demo.SALIDA / "notas_revision.json"
    notas = json.loads(notas_f.read_text(encoding="utf-8")) if notas_f.exists() else {}
    modos = [("Qwen3.8-27B pensando (medium)", r, checks, dec, notas.get("pensar", []))]
    if "sin_pensar" in resp:
        rr = resp["sin_pensar"]
        c2, d2 = demo.validar(esc, rr["respuesta"], v["arbol"])
        modos.append(("Qwen3.8-27B sin pensar", rr, c2, d2, notas.get("sin_pensar", [])))
    instr = "".join(f"<li><b>{_e(i['para'])}</b> ({_e(i['rol'])}): {_e(i['texto'].split(': ', 1)[-1])}</li>"
                    for i in esc["plan"]["instrucciones"])
    avisos = "".join(f"<li>{_e(a)}</li>" for a in esc.get("avisos", []))
    hitos = [(0, "Alerta: P1 en paro, acostado en la cama del dormitorio 1", "P1"),
             (tl["t_comp"], "P2 llega y comprime (protocolo)", "P2"),
             (tl["t_dea"], "P3 llega con el DEA (protocolo)", "P3"),
             (tl["t_bajar"] + 3, "Entre los dos, P1 queda en el piso (instrucción del protocolo)", "P1"),
             (tl["t_llm"], "Llega la decisión del Qwen pensando; el código la revisa", "ok")]
    if len(modos) > 1:
        rr = modos[1][1]
        frio = rr["segundos"] + (tl["lectura_s"] if (rr.get("tokens_cache") or 0) > 0 else 0)
        hitos.insert(-1, (frio, "Habría llegado la del Qwen sin pensar (en frío)", "suave"))
    hitos_html = "".join(f"<li><span class='t'>{_num(t, 0)} s</span><span class='punto' style='background:var(--{c})'>"
                         f"</span>{_e(x)}</li>" for t, x, c in sorted(hitos))
    pagina = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Demo del orquestador</title>
<style>
:root {{ --fondo:#f7f7f8; --caja:#fff; --texto:#16171a; --suave:#5d6068; --borde:#e3e4e8; --ok:#16a34a;
        --aviso:#ca8a04; --rechazo:#dc2626; --P1:#ef4444; --P2:#3b82f6; --P3:#f97316; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fondo:#101114; --caja:#1c1e23; --texto:#ececec; --suave:#9a9ca3;
        --borde:#2c2f36; --ok:#22c55e; --aviso:#eab308; --rechazo:#ef4444; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--fondo); color:var(--texto); font:16px/1.55 "Segoe UI",system-ui,sans-serif }}
main {{ max-width:1100px; margin:0 auto; padding:24px 16px 64px }}
h1 {{ font-size:28px; margin:0 0 4px }} h2 {{ font-size:22px; margin:0 0 12px }} h3 {{ font-size:16px; margin:20px 0 6px }}
.sub {{ color:var(--suave); margin:0 0 20px }}
video {{ width:100%; border-radius:10px; background:#000 }}
section {{ background:var(--caja); border:1px solid var(--borde); border-radius:12px; padding:20px; margin-top:20px }}
.cifras {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:10px }}
.cifras div {{ border:1px solid var(--borde); border-radius:8px; padding:10px 12px }}
.cifras span {{ display:block; color:var(--suave); font-size:13px }} .cifras b {{ font-size:17px }}
.lista {{ margin:0; padding-left:0; list-style:none }} .lista li {{ padding:4px 0; border-bottom:1px solid var(--borde) }}
.bloq {{ color:var(--rechazo) }} .etq {{ font-size:12px; border:1px solid currentColor; border-radius:4px; padding:0 5px }}
.punto {{ display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:8px; vertical-align:middle }}
.linea {{ list-style:none; padding:0; margin:0 }} .linea li {{ padding:5px 0 }}
.linea .t {{ display:inline-block; width:70px; font-variant-numeric:tabular-nums; color:var(--suave) }}
pre {{ white-space:pre-wrap; word-break:break-word; font:13px/1.5 Consolas,monospace; background:var(--fondo);
       border:1px solid var(--borde); border-radius:8px; padding:12px; max-height:520px; overflow:auto }}
summary {{ cursor:pointer; font-weight:600; margin-top:16px }}
.nota {{ color:var(--suave); font-size:14px }}
</style></head><body><main>
<h1>El orquestador en una emergencia simulada</h1>
<p class="sub">Casa HM3D 00861 · P1 en paro sobre la cama del dormitorio 1 · protocolo fijo en código + Qwen3.8-27B
(pesos oficiales, Kaggle 2×T4). Todo lo que dijo el modelo está abajo, completo y sin editar.
<a href="grafo_vivo.html">Ver cómo cambia el grafo del mundo y qué parte lee el orquestador →</a></p>
<video src="demo_orquestador.mp4" controls preload="metadata"></video>
<p class="nota">En el video el reloj va ×2 mientras pasa la acción, en avance rápido mientras solo falta el LLM y ×1 en
la revisión. Las personas son marcadores; rutas y distancias salen del piso del escaneo, a 1,2 m/s.</p>
<section><h2>Qué pasó, segundo a segundo</h2><ul class="linea">{hitos_html}</ul>
<p class="nota">La acción crítica la decide el código en milisegundos y no espera al LLM. El orquestador llega
después a confirmar, coordinar y señalar riesgos, y nada de lo que propone llega a alguien sin pasar la revisión.</p>
{''.join(f'<p class="nota">{_e(n)}</p>' for n in notas.get('ambos', []))}</section>
<section><h2>Protocolo fijo (código, sin LLM)</h2><h3>Instrucciones en t = 0</h3><ul class="lista">{instr}</ul>
<h3>Avisos automáticos</h3><ul class="lista">{avisos}</ul></section>
{''.join(bloque_modo(n, rr_, c_, d_, roles, tl['lectura_s'], nt) for n, rr_, c_, d_, nt in modos)}
<section><h2>Lo que le llegó al modelo</h2><p class="nota">El prompt completo: la memoria del grafo de la casa (plantas,
piezas, áreas, objetos, zonas RCP y conexiones), los hechos del momento y el formato de respuesta.</p>
<details><summary>Prompt ({_num(r.get('tokens_prompt') or 0)} tokens)</summary><pre>{_e((demo.SALIDA / 'prompt.txt').read_text(encoding='utf-8'))}</pre></details></section>
</main></body></html>"""
    archivo = demo.SALIDA / "demo.html"
    archivo.write_text(pagina, encoding="utf-8")
    print(archivo)
    return archivo


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    generar()
