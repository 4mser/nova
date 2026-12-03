"""Foto al lado de su nube de puntos, vista desde el mismo lugar donde se saco la foto.

    python comparar_foto.py resultados/20261123_102256          # escribe comparativa.html en esa carpeta

Usa mapas.npz (un punto 3D por pixel, en el marco de la camara). La nube va completa, sin submuestrear,
y cada punto se dibuja del tamano que ocupaba su pixel: desde la vista de la foto la nube la cubre entera,
y al girar se ve la profundidad. Todo queda embebido en un solo HTML que se abre sin servidor.
"""
import argparse
import base64
import io
import math
import sys
from pathlib import Path

import numpy as np

TOL_BORDE = 0.04  # salto de profundidad relativo con un vecino que marca un borde (puntos "voladores")


def mascara_bordes(z, tol=TOL_BORDE):
    """True donde el pixel no esta en un salto de profundidad con alguno de sus 4 vecinos."""
    ok = np.ones_like(z, dtype=bool)
    for eje in (0, 1):
        dz = np.abs(np.diff(z, axis=eje)) / np.minimum(
            np.take(z, range(z.shape[eje] - 1), axis=eje), np.take(z, range(1, z.shape[eje]), axis=eje))
        salto = dz > tol
        if eje == 0:
            ok[:-1] &= ~salto
            ok[1:] &= ~salto
        else:
            ok[:, :-1] &= ~salto
            ok[:, 1:] &= ~salto
    return ok


def empaquetar(m, sin_bordes=True):
    P, rgb, valido = m["puntos"], m["rgb"], m["valido"].copy()
    z = P[..., 2]
    valido &= np.isfinite(P).all(-1) & (z > 0)
    if sin_bordes:
        valido &= mascara_bordes(np.where(valido, z, np.inf))
    pts = P[valido].astype(np.float32)
    # marco de three.js: la camara de la foto en el origen mirando a -z, con y hacia arriba
    pts[:, 1] *= -1
    pts[:, 2] *= -1
    lo, hi = pts.min(0), pts.max(0)
    q = np.round((pts - lo) / (hi - lo) * 65535).astype("<u2")
    col = rgb[valido].astype(np.uint8)
    datos = q.tobytes() + col.tobytes()
    return datos, len(pts), lo, hi, float(np.median(-pts[:, 2]))


def foto_jpg(rgb):
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG", quality=92)
    return buf.getvalue()


PLANTILLA = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Foto y nube 3D</title>
<style>
:root{--fondo:#f4f5f7;--texto:#1d2330;--suave:#5b6577;--borde:#d5d9e0;--boton:#ffffff}
@media (prefers-color-scheme: dark){:root{--fondo:#12151b;--texto:#e6e9ef;--suave:#9aa3b2;--borde:#2c323d;--boton:#1c2129}}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
header{padding:14px 16px 6px}
h1{font-size:18px;margin:0 0 2px}
header p{margin:0;color:var(--suave);font-size:13px}
.par{display:flex;gap:16px;justify-content:center;align-items:flex-start;padding:10px 16px}
figure{margin:0;display:flex;flex-direction:column;gap:6px}
.panel{height:min(78vh,calc((100vw - 64px) / 2 * 4 / 3));aspect-ratio:__ASPECTO__;border-radius:10px;overflow:hidden;
  border:1px solid var(--borde);background:#0b0d11;position:relative}
.panel img,.panel canvas{width:100%;height:100%;display:block}
.panel canvas{touch-action:none;cursor:grab}
figcaption{font-size:13px;color:var(--suave)}
.mando{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;justify-content:center;padding:4px 16px 18px}
button{font:inherit;font-size:14px;padding:6px 12px;border-radius:8px;border:1px solid var(--borde);background:var(--boton);color:var(--texto);cursor:pointer}
button[aria-pressed="true"]{border-color:#3b82f6;box-shadow:inset 0 0 0 1px #3b82f6}
label{font-size:14px;display:flex;gap:8px;align-items:center}
#cargando{position:absolute;inset:0;display:grid;place-items:center;color:#cfd5df;font-size:14px}
@media (max-width:700px){.par{flex-direction:column;align-items:center}.panel{height:auto;width:calc(100vw - 32px)}}
</style>
</head>
<body>
<header>
<h1>Foto y su nube de puntos en 3D</h1>
<p>__N__ puntos, uno por píxel (MoGe-2). La vista 3D parte desde donde sacaste la foto: si el modelo está bien, las dos calzan. Arrastra para girar, rueda para acercar.</p>
</header>
<div class="par">
  <figure><div class="panel"><img alt="Foto original" src="data:image/jpeg;base64,__FOTO__"></div><figcaption>Foto</figcaption></figure>
  <figure><div class="panel" id="panel3d"><canvas id="lienzo"></canvas><div id="cargando">Cargando la nube…</div></div><figcaption>Nube de puntos 3D</figcaption></figure>
</div>
<div class="mando">
  <button id="reset">Vista de la foto</button>
  <button id="mover" aria-pressed="false">▶ Mover</button>
  <label>Tamaño del punto <input id="tam" type="range" min="0.15" max="2" step="0.05" value="1.15"></label>
</div>
<script type="importmap">
{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js",
"three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const N = __N__, LO = __LO__, HI = __HI__, ZMED = __ZMED__, FOVY = __FOVY__, PIX = __PIX__, ASPECTO = __ASPECTO__;
const B64 = "__NUBE__";

const lienzo = document.getElementById("lienzo");
const renderer = new THREE.WebGLRenderer({ canvas: lienzo, antialias: false });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setClearColor(0x0b0d11);
const escena = new THREE.Scene();
const camara = new THREE.PerspectiveCamera(FOVY, ASPECTO, 0.01, 200);
const controles = new OrbitControls(camara, lienzo);
controles.enableDamping = true;

function vistaFoto() {
  camara.position.set(0, 0, 0);
  camara.up.set(0, 1, 0);
  controles.target.set(0, 0, -ZMED);
  controles.update();
}
vistaFoto();

const bytes = new Uint8Array(await (await fetch("data:application/octet-stream;base64," + B64)).arrayBuffer());
const q = new Uint16Array(bytes.buffer, 0, N * 3);
const pos = new Float32Array(N * 3);
for (let i = 0; i < N * 3; i++) { const e = i % 3; pos[i] = LO[e] + (q[i] / 65535) * (HI[e] - LO[e]); }
const geo = new THREE.BufferGeometry();
geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
geo.setAttribute("acolor", new THREE.BufferAttribute(bytes.subarray(N * 6, N * 9), 3, true));

// cada punto mide en el mundo lo que media su pixel a esa distancia de la camara de la foto
const mat = new THREE.ShaderMaterial({
  uniforms: { uEscala: { value: 1 }, uPix: { value: PIX }, uK: { value: 1.15 } },
  vertexShader: `
    attribute vec3 acolor; varying vec3 vColor;
    uniform float uEscala, uPix, uK;
    void main() {
      vColor = acolor;
      vec4 mv = modelViewMatrix * vec4(position, 1.0);
      gl_Position = projectionMatrix * mv;
      float lado = length(position) * uPix * uK;
      gl_PointSize = clamp(lado * uEscala / -mv.z, 1.0, 48.0);
    }`,
  fragmentShader: `varying vec3 vColor; void main() { gl_FragColor = vec4(vColor, 1.0); }`,
});
escena.add(new THREE.Points(geo, mat));
document.getElementById("cargando").remove();

function ajustar() {
  const w = lienzo.clientWidth, h = lienzo.clientHeight;
  renderer.setSize(w, h, false);
  camara.aspect = w / h;
  camara.updateProjectionMatrix();
  mat.uniforms.uEscala.value = camara.projectionMatrix.elements[5] * renderer.getDrawingBufferSize(new THREE.Vector2()).y / 2;
}
new ResizeObserver(ajustar).observe(lienzo);
ajustar();

let moviendo = false, t0 = 0;
const botonMover = document.getElementById("mover");
botonMover.onclick = () => {
  moviendo = !moviendo; t0 = performance.now();
  botonMover.setAttribute("aria-pressed", moviendo); botonMover.textContent = moviendo ? "■ Parar" : "▶ Mover";
  if (moviendo) vistaFoto();
};
document.getElementById("reset").onclick = () => {
  moviendo = false; botonMover.setAttribute("aria-pressed", false); botonMover.textContent = "▶ Mover"; vistaFoto();
};
document.getElementById("tam").oninput = (e) => { mat.uniforms.uK.value = +e.target.value; };

renderer.setAnimationLoop((ahora) => {
  if (moviendo) {  // vaiven de +-15 grados alrededor del centro de la escena: se ve la profundidad
    const a = 0.26 * Math.sin((ahora - t0) / 1400);
    camara.position.set(ZMED * Math.sin(a), 0, -ZMED + ZMED * Math.cos(a));
    camara.lookAt(0, 0, -ZMED);
  } else controles.update();
  renderer.render(escena, camara);
});
window.visor = { camara, controles, mat, renderer, N };  // para revisar desde la consola
</script>
</body>
</html>
"""


def comparativa(carpeta, sin_bordes=True):
    carpeta = Path(carpeta)
    m = np.load(carpeta / "mapas.npz", allow_pickle=False)
    alto, ancho = m["rgb"].shape[:2]
    fy = float(m["intrinsecos"][1, 1]) * alto  # intrinsecos normalizados por el tamano de la imagen
    datos, n, lo, hi, zmed = empaquetar(m, sin_bordes)
    reemplazos = {
        "__ASPECTO__": f"{ancho / alto:.6f}",
        "__N__": str(n),
        "__LO__": str([round(float(v), 5) for v in lo]),
        "__HI__": str([round(float(v), 5) for v in hi]),
        "__ZMED__": f"{zmed:.4f}",
        "__FOVY__": f"{math.degrees(2 * math.atan(alto / 2 / fy)):.4f}",
        "__PIX__": f"{1 / fy:.7f}",
        "__FOTO__": base64.b64encode(foto_jpg(m["rgb"])).decode(),
        "__NUBE__": base64.b64encode(datos).decode(),
    }
    html = PLANTILLA
    for k, v in reemplazos.items():
        html = html.replace(k, v)
    destino = carpeta / "comparativa.html"
    destino.write_text(html, encoding="utf-8")
    return destino, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("carpeta")
    ap.add_argument("--con-bordes", action="store_true", help="no quitar los puntos de los saltos de profundidad")
    a = ap.parse_args()
    destino, n = comparativa(a.carpeta, sin_bordes=not a.con_bordes)
    print(f"{n} puntos -> {destino} ({destino.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    sys.exit(main())
