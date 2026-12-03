"""Capturas de las interfaces para el informe completo (capítulos 6 a 8: el modo departamento, los datos públicos y el
orquestador): la página del celular en modo departamento, el visor 3D, el árbol del mundo, las redes contra la verdad,
la demo del orquestador y el grafo vivo.

    python visor.py                               # en otra consola: sirve la raíz del repo en http://127.0.0.1:8765
    python docs/diagrama/gen_capturas.py          # desde la raíz del repo; escribe docs/diagrama/gen/cap_*.png
    python docs/diagrama/gen_capturas.py celular  # o solo un grupo: celular, visor, arbol, redes, demo, vivo, copiar

Solo abre páginas que ya existen en resultados/ y orquestador/; no corre redes ni recalcula nada. Fuerza el modo claro
para que las capturas se lean impresas. Las vistas del visor 3D pueden salir con otro ángulo de una corrida a otra
(la cámara del visor se acomoda mientras carga la nube); antes de reemplazar las del informe, mirarlas. El grupo «celular» levanta en_vivo.py un momento en el puerto 8797, sin
celular ni procesamiento, y abre la página con la cámara de prueba de Chrome (por eso se ve un patrón verde).
"""
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = Path(__file__).resolve().parent / "gen"
URL = "http://127.0.0.1:8765"


def esperar(seg):
    time.sleep(seg)


def visor(pag, nombre, archivo, color="foto", arriba=False, grafo=False, etiquetas=False, zonas=True, espera=6,
          pasos=True, zoom=0, recorte=None, panel=None):
    """El visor 3D (visor/index.html) con un resultado elegido en su selector."""
    pag.goto(f"{URL}/visor/")
    pag.wait_for_selector(f"#sel option[value='{nombre}']", state="attached", timeout=30000)
    pag.uncheck("#seguir")
    pag.select_option("#sel", nombre)
    esperar(espera)
    pag.click(f"#colores button[data-color='{color}']")
    for sel, valor in (("#verGrafo", grafo), ("#verEtiq", etiquetas), ("#verZonas", zonas), ("#verPasos", pasos)):
        (pag.check if valor else pag.uncheck)(sel)
    if arriba:
        pag.click("#arriba")
    esperar(2)
    if zoom:                             # la rueda sobre el centro de la escena acerca la vista (OrbitControls)
        pag.mouse.move(900, 450)
        for _ in range(zoom):
            pag.mouse.wheel(0, -240)
            esperar(0.15)
    esperar(3)
    pag.screenshot(path=str(SALIDA / archivo), clip=recorte or {"x": 0, "y": 0, "width": 1440, "height": 900})
    print(SALIDA / archivo)
    if panel:                            # el panel de controles, solo, para que su texto se lea impreso
        pag.locator("#panel").screenshot(path=str(SALIDA / panel))
        print(SALIDA / panel)


def grafo_mundo(pag):
    pag.goto(f"{URL}/resultados/hm3d_00861/grafo_mundo.html")
    esperar(4)
    guardar(pag, "cap_arbol_inicio.png")
    pag.click("#abrirTodo")
    esperar(3)
    guardar(pag, "cap_arbol_abierto.png")
    pag.fill("#buscar", "o161")          # la cama del dormitorio 1, la que usa la demo
    pag.press("#buscar", "Enter")
    esperar(2)
    nodo = pag.locator("text=/o161 bed/").first
    if nodo.count():
        nodo.click()
        esperar(2)
    guardar(pag, "cap_arbol_objeto.png")
    pag.locator("#panel").screenshot(path=str(SALIDA / "cap_arbol_detalle.png"))
    print(SALIDA / "cap_arbol_detalle.png")
    pag.click("#verTexto")
    esperar(2)
    pag.locator("#panel").screenshot(path=str(SALIDA / "cap_arbol_texto.png"))
    print(SALIDA / "cap_arbol_texto.png")


def guardar(pag, archivo, **kw):
    pag.screenshot(path=str(SALIDA / archivo), **kw)
    print(SALIDA / archivo)


def comparacion(pag):
    pag.goto(f"{URL}/resultados/hm3d_00861_redes/comparacion.html")
    esperar(3)
    # las dos tablas de arriba a la izquierda (la medida y el acierto por categoría), sin las filas de fotos
    caja = pag.evaluate("""() => { const r = [...document.querySelectorAll('table')].map(e => e.getBoundingClientRect());
        return {w: Math.max(...r.map(a => a.right)) + 8, h: Math.max(...r.map(a => a.bottom)) + 30}; }""")
    guardar(pag, "cap_redes_inicio.png", full_page=True,
            clip={"x": 0, "y": 0, "width": max(caja["w"], 700), "height": caja["h"]})
    filas = pag.locator(".fila")
    if filas.count() > 3:
        filas.nth(3).scroll_into_view_if_needed()
        esperar(1)
        filas.nth(3).screenshot(path=str(SALIDA / "cap_redes_fila.png"))
        print(SALIDA / "cap_redes_fila.png")


def demo(pag):
    pag.goto(f"{URL}/resultados/demo_orquestador/demo.html")
    esperar(3)
    secciones = pag.locator("section")
    nombres = ["cap_demo_linea.png", "cap_demo_protocolo.png", "cap_demo_pensando.png", "cap_demo_sin_pensar.png"]
    for k, archivo in enumerate(nombres):
        if k < secciones.count():
            s = secciones.nth(k)
            # el razonamiento completo es muy largo: se cierra para que la captura muestre la decisión y la revisión
            for d in s.locator("details[open]").all():
                d.evaluate("e => e.removeAttribute('open')")
            s.scroll_into_view_if_needed()
            s.screenshot(path=str(SALIDA / archivo))
            print(SALIDA / archivo)


def grafo_vivo(pag):
    pag.goto(f"{URL}/resultados/demo_orquestador/grafo_vivo.html")
    esperar(3)
    botones = pag.locator("#saltos button")
    for k in range(botones.count()):     # los saltos de la página: alerta, compresiones, DEA, P1 en el piso, Qwen
        botones.nth(k).click()
        esperar(1.5)
        t = int(botones.nth(k).inner_text().split(" s")[0].strip())
        if t in (20, 327):
            izq, der = pag.locator(".rejilla > section").nth(0), pag.locator(".rejilla > section").nth(1)
            izq.screenshot(path=str(SALIDA / f"cap_vivo_izq_t{t:03d}.png"))
            recortar_blanco(SALIDA / f"cap_vivo_izq_t{t:03d}.png")   # la columna se estira al alto de la otra
            der.screenshot(path=str(SALIDA / f"cap_vivo_der_t{t:03d}.png"))
            print(SALIDA / f"cap_vivo_izq_t{t:03d}.png", SALIDA / f"cap_vivo_der_t{t:03d}.png")
        if t == 20:
            guardar(pag, "cap_vivo_pagina.png")


def celular(nav):
    """La página del celular en modo departamento (en_vivo.py --depto), en un viewport de teléfono."""
    proc = subprocess.Popen([sys.executable, "en_vivo.py", "--sin-celular", "--sin-procesar", "--sin-abrir", "--depto",
                             "--puerto", "8797"], cwd=RAIZ, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        esperar(4)
        ctx = nav.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3, color_scheme="light",
                              is_mobile=True, has_touch=True, permissions=["camera"])
        pag = ctx.new_page()
        pag.goto("http://127.0.0.1:8797/celular")
        esperar(4)
        guardar(pag, "cap_celular_depto.png")
        ctx.close()
    finally:
        proc.terminate()


def recortar_contenido(ruta, margen=40):
    """Corta el fondo oscuro del visor alrededor de la nube (píxeles con algún canal sobre 110)."""
    import numpy as np
    from PIL import Image
    im = Image.open(ruta).convert("RGB")
    ys, xs = np.where(np.asarray(im).max(axis=2) > 110)
    if len(xs):
        x0, x1 = np.percentile(xs, [0.5, 99.5]).astype(int)
        y0, y1 = np.percentile(ys, [0.5, 99.5]).astype(int)
        im.crop((max(x0 - margen, 0), max(y0 - margen, 0), min(x1 + margen, im.width),
                 min(y1 + margen, im.height))).save(ruta)


def recortar_blanco(ruta):
    """Corta el blanco de abajo de una captura (la última fila con tinta, más 30 px)."""
    import numpy as np
    from PIL import Image
    im = Image.open(ruta).convert("RGB")
    filas = np.where((np.asarray(im.convert("L")) < 200).sum(axis=1) > 3)[0]
    if len(filas):
        im.crop((0, 0, im.width, min(int(filas.max()) + 30, im.height))).save(ruta)


def copiar():
    """Imágenes que ya dejaron los algoritmos, con el nombre que usa el documento."""
    import shutil
    pares = [("resultados/ronda_20261126_ihckq6s2/hoja_fotos.jpg", "fig_ronda_hoja.jpg"),
             ("resultados/ronda_20261126_ihckq6s2/mapa_giroscopio.png", "fig_ronda_giroscopio.png"),
             ("resultados/depto_ronda_cocina/planta.png", "fig_ronda_planta.png"),
             ("resultados/hm3d_00861_casa/planta_verdad.png", "fig_hm3d_planta_verdad.png")]
    pares += [(f"trabajo/demo_orquestador/cuadros/cuadro_{k}.png", f"fig_video_c{k}.png") for k in range(8)]
    for origen, destino in pares:
        shutil.copy(RAIZ / origen, SALIDA / destino)
        print(SALIDA / destino)


def main():
    SALIDA.mkdir(exist_ok=True)
    with sync_playwright() as p:
        # El visor es WebGL: con la GPU real (ventana visible) dibuja en segundos; sin ella, SwiftShader no alcanza.
        nav = p.chromium.launch(headless=False, args=["--ignore-gpu-blocklist", "--use-fake-ui-for-media-stream",
                                                      "--use-fake-device-for-media-stream"])
        ctx = nav.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="light")
        pag = ctx.new_page()
        pag.set_default_timeout(120000)
        # las páginas de texto, más angostas: impresas al ancho de la hoja, su letra queda de unos 8 a 10 pt
        ctx2 = nav.new_context(viewport={"width": 1100, "height": 800}, device_scale_factor=2, color_scheme="light")
        pag2 = ctx2.new_page()
        pag2.set_default_timeout(120000)
        quien = sys.argv[1:] or ["celular", "visor", "arbol", "redes", "demo", "vivo", "copiar"]
        if "celular" in quien:
            celular(nav)
        if "visor" in quien:
            sin_panel = {"x": 330, "y": 0, "width": 1110, "height": 900}
            visor(pag, "depto_ronda_cocina", "cap_visor_cocina_arriba.png", arriba=True, zoom=4, recorte=sin_panel,
                  panel="cap_visor_panel.png")
            visor(pag, "depto_ronda_cocina", "cap_visor_cocina_cat.png", color="cat", arriba=True, zoom=4,
                  recorte=sin_panel)
            visor(pag, "depto_hs_050_003_avance", "cap_visor_hypersim.png", color="cat", arriba=True, zoom=14,
                  recorte={"x": 380, "y": 60, "width": 1040, "height": 780})
            recortar_contenido(SALIDA / "cap_visor_hypersim.png")
            visor(pag, "hm3d_00861_planta0", "cap_visor_hm3d_grafo.png", grafo=True, etiquetas=True, arriba=True,
                  espera=10, recorte=sin_panel)
        if "arbol" in quien:
            grafo_mundo(pag2)
        if "redes" in quien:
            comparacion(pag2)
        if "demo" in quien:
            demo(pag2)
        if "vivo" in quien:
            grafo_vivo(pag2)
        if "copiar" in quien:
            copiar()
        nav.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
