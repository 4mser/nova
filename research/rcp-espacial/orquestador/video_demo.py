"""Video de la demo del orquestador: recorrido por la casa HM3D 00861 con las decisiones y el razonamiento del Qwen.

    python -m orquestador.video_demo             # resultados/demo_orquestador/demo_orquestador.mp4
    python -m orquestador.video_demo --cuadros   # solo unos cuadros PNG para revisar el diseño

Un reloj de simulación en segundos reales desde la alerta; el video corre a la velocidad que dice la pantalla.
- El protocolo fijo actúa en t = 0 (roles e instrucciones, en código, sin LLM).
- P3 camina su ruta por el piso a 1,2 m/s (aviso.VEL_M_S), toma el DEA (3 s) y llega donde P1: la cámara es su vista.
- P2 camina a 1,2 m/s y comprime al llegar (marcador azul). Con ayuda, bajan a P1 al piso (instrucción del protocolo).
- El razonamiento del Qwen sale al ritmo medido en Kaggle (lectura del prompt + tokens a su velocidad) y su decisión
  llega cuando llegó allá; el código la revisa antes de mostrarla. El texto del razonamiento es el del modelo, sin
  editar. Las personas son marcadores; rutas y distancias son las del piso del escaneo.
"""
import argparse
import json
import math
import sys
import textwrap
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

ANCHO, ALTO = 1600, 900
V3D_W, V3D_H = 1040, 780
Y3D = 60
PANEL_X = V3D_W
FPS = 24
INTRO_S, CIERRE_S = 5.0, 7.0
VEL = 1.2
T_TOMAR = 3.0
OJOS_M = 1.55
FOV = 78
F = "C:/Windows/Fonts/"
COL = {"fondo": (16, 17, 20), "caja": (28, 30, 35), "texto": (236, 236, 236), "suave": (150, 152, 158),
       "ok": (34, 197, 94), "aviso": (234, 179, 8), "rechazo": (239, 68, 68), "P2": (59, 130, 246),
       "P3": (249, 115, 22), "P1": (239, 68, 68), "DEA": (34, 197, 94), "zona": (6, 182, 212), "ruta": (250, 204, 21)}


def fuente(nombre, tam):
    return ImageFont.truetype(F + nombre, tam)


FT = {"titulo": fuente("segoeuib.ttf", 22), "h": fuente("segoeuib.ttf", 17), "t": fuente("segoeui.ttf", 16),
      "s": fuente("segoeui.ttf", 14), "mono": fuente("consola.ttf", 14), "grande": fuente("segoeuib.ttf", 34),
      "medio": fuente("segoeui.ttf", 22)}


class Trayecto:
    """Polilínea suavizada con posición y rumbo por distancia recorrida."""

    def __init__(self, puntos, ventana=9):
        p = np.asarray(puntos, float)[:, :2]
        if len(p) > ventana:
            k = np.ones(ventana) / ventana
            q = np.column_stack([np.convolve(np.pad(p[:, i], ventana // 2, mode="edge"), k, "valid")
                                 for i in (0, 1)])
            q[0], q[-1] = p[0], p[-1]
            p = q
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        self.p, self.s, self.L = p, np.concatenate([[0], np.cumsum(seg)]), float(seg.sum())

    def en(self, d):
        d = float(np.clip(d, 0, self.L))
        i = min(int(np.searchsorted(self.s, d, side="right")) - 1, len(self.p) - 2)
        t = (d - self.s[i]) / max(self.s[i + 1] - self.s[i], 1e-9)
        return self.p[i] + t * (self.p[i + 1] - self.p[i])

    def rumbo(self, d, adelante=1.2):
        a, b = self.en(d - 0.2), self.en(d + adelante)
        if np.linalg.norm(b - a) < 1e-3:
            a, b = self.en(d - adelante), self.en(d)
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def distancia_a(self, xy):
        return float(self.s[int(np.argmin(np.linalg.norm(self.p - np.asarray(xy)[:2], axis=1)))])


# ---------------------------------------------------------------- datos

def cargar():
    from orquestador import demo
    esc = json.loads((demo.SALIDA / "escenario.json").read_text(encoding="utf-8"))
    v = demo._verdad()
    resp = {}
    archivo = demo.SALIDA / "respuestas.jsonl"
    if archivo.exists():
        for l in archivo.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            resp[r["modo"]] = r
    return esc, v, resp


def linea_de_tiempo(esc, r, checks):
    t_comp = esc["plan"]["tiempos_s"]["llega_quien_comprime"]
    t_dea = esc["plan"]["tiempos_s"]["llega_dea"]
    tok_s = r.get("tok_s") or 19.0
    pensar_s = (r.get("tokens_salida") or 0) / tok_s
    lectura_s = max(r["segundos"] - pensar_s, 0.0)
    t_llm = r["segundos"]
    fin = max(t_llm + 1.6 * len(checks) + 8, t_dea + 10, 35)
    return {"t_comp": t_comp, "t_dea": t_dea, "t_llm": t_llm, "lectura_s": lectura_s, "tok_s": tok_s,
            "t_bajar": t_dea + 4, "fin": fin}


# ---------------------------------------------------------------- escena 3D

def _mat(color, alfa=1.0):
    import pyrender
    return pyrender.MetallicRoughnessMaterial(baseColorFactor=[*(c / 255 for c in color), alfa], metallicFactor=0.0,
                                              roughnessFactor=1.0, alphaMode="BLEND" if alfa < 1 else "OPAQUE")


def _persona(alto):
    import trimesh
    cuerpo = trimesh.creation.cylinder(radius=0.17, height=alto - 0.3)
    cuerpo.apply_translation([0, 0, (alto - 0.3) / 2])
    cabeza = trimesh.creation.icosphere(subdivisions=2, radius=0.14)
    cabeza.apply_translation([0, 0, alto - 0.14])
    return trimesh.util.concatenate([cuerpo, cabeza])


def _cinta(puntos, z, ancho=0.07, paso=0.2):
    import trimesh
    tr = Trayecto(puntos)
    ds = np.arange(0, tr.L, paso)
    tris, verts = [], []
    for d0, d1 in zip(ds, ds[1:]):
        a, b = tr.en(d0), tr.en(d1)
        n = np.array([-(b - a)[1], (b - a)[0]])
        n = n / max(np.linalg.norm(n), 1e-9) * ancho / 2
        k = len(verts)
        verts += [[*(a + n), z], [*(a - n), z], [*(b - n), z], [*(b + n), z]]
        tris += [[k, k + 1, k + 2], [k, k + 2, k + 3], [k, k + 2, k + 1], [k, k + 3, k + 2]]
    return trimesh.Trimesh(np.array(verts), np.array(tris), process=False)


def _poligono(esq, z):
    import trimesh
    v = np.array([[x, y, z] for x, y in esq])
    return trimesh.Trimesh(v, np.array([[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]]), process=False)


def _pose(x, y, z, yaw_grados=0.0, eje_largo_y=False):
    T = np.eye(4)
    c, s = math.cos(math.radians(yaw_grados)), math.sin(math.radians(yaw_grados))
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    if eje_largo_y:  # cápsula acostada: su eje z pasa a y
        R = R @ np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0.0]])
    T[:3, :3], T[:3, 3] = R, [x, y, z]
    return T


class Escena3D:
    def __init__(self, esc, v):
        import pyrender
        import trimesh
        from publico import hm3d, hm3d_fotos
        self.pr = pyrender
        # hm3d.verdad deja el piso más bajo en z = 0 (resta dz); la malla tiene su propio cero: aquí se devuelve
        P, _, oid = hm3d.nube(esc["escena"])
        obj = hm3d.leer_semantica(hm3d.DATOS / esc["escena"])
        piso_ids = [k for k, o in obj.items() if hm3d.categoria(o["clase"]) == 1]
        self.dz = float(np.percentile(P[np.isin(oid, piso_ids), 2], 1))
        self.z0 = v["plantas"][0]["z_piso"] + self.dz
        glb = hm3d.DATOS / esc["escena"] / f"{esc['escena'].split('-', 1)[1]}.glb"
        self.sc = hm3d_fotos.escena_pyrender(glb)
        K = hm3d_fotos.K_de(V3D_W, V3D_H, FOV)
        self.cam = self.sc.add(pyrender.IntrinsicsCamera(K[0, 0], K[1, 1], K[0, 2], K[1, 2], znear=0.05, zfar=60))
        self.rend = pyrender.OffscreenRenderer(V3D_W, V3D_H)
        cama = next(o for o in v["objetos"] if o["id"] == "o161")
        self.cama = cama
        self.tope_cama = cama["centro"][2] + cama["dims_m"][2] / 2
        z3 = next(z for z in v["zonas"] if z["id"] == "z3")
        self.z3 = z3
        for z in v["zonas"]:
            if z["planta"] == 0:
                self.sc.add(pyrender.Mesh.from_trimesh(_poligono(z["esquinas"], self.z0 + 0.012),
                                                       material=_mat(COL["zona"], 0.45)))
        self.sc.add(pyrender.Mesh.from_trimesh(_cinta(esc["rutas"]["P3"], self.z0 + 0.02),
                                               material=_mat(COL["ruta"], 0.9)))
        cap = trimesh.creation.capsule(height=1.35, radius=0.17)
        self.p1 = self.sc.add(pyrender.Mesh.from_trimesh(cap, material=_mat(COL["P1"])), pose=np.eye(4))
        self.p2_pie = pyrender.Mesh.from_trimesh(_persona(1.65), material=_mat(COL["P2"]))
        self.p2_rod = pyrender.Mesh.from_trimesh(_persona(1.05), material=_mat(COL["P2"]))
        self.n_pie, self.n_rod = self.sc.add(self.p2_pie), self.sc.add(self.p2_rod)
        caja = trimesh.creation.box(extents=[0.3, 0.14, 0.34])
        self.dea_m = pyrender.Mesh.from_trimesh(caja, material=_mat(COL["DEA"]))
        self.n_dea = self.sc.add(self.dea_m)
        self.flags = pyrender.RenderFlags.FLAT

    def _subir(self, T):
        T = np.array(T, float)
        T[2, 3] += self.dz
        return T

    def render(self, est):
        from publico import hm3d_fotos
        self.sc.set_pose(self.p1, self._subir(est["p1_pose"]))
        vis = est.get("p2_visible", True)
        self.p2_pie.is_visible, self.p2_rod.is_visible = vis and not est["p2_rodillas"], vis and est["p2_rodillas"]
        self.sc.set_pose(self.n_pie if not est["p2_rodillas"] else self.n_rod, self._subir(est["p2_pose"]))
        self.dea_m.is_visible = est["dea_pose"] is not None
        if est["dea_pose"] is not None:
            self.sc.set_pose(self.n_dea, self._subir(est["dea_pose"]))
        x, y = est["cam_xy"]
        self.sc.set_pose(self.cam, hm3d_fotos.pose_gl(x, y, self.z0 + est["cam_z"], est["cam_rumbo"], est["cam_cabeceo"]))
        color, _ = self.rend.render(self.sc, flags=self.flags)
        return Image.fromarray(color[..., :3])


# ---------------------------------------------------------------- estado por instante

class Simulacion:
    def __init__(self, esc, v, tl):
        self.esc, self.tl = esc, tl
        self.r3 = Trayecto(esc["rutas"]["P3"])
        self.r2 = Trayecto(esc["rutas"]["P2"])
        self.d_dea = self.r3.distancia_a(esc["dea"]["pos"])
        self.z0 = v["plantas"][0]["z_piso"]
        cama = next(o for o in v["objetos"] if o["id"] == "o161")
        self.cama_xy = np.array(cama["centro"][:2])
        self.tope = cama["centro"][2] + cama["dims_m"][2] / 2
        self.z3 = next(z for z in v["zonas"] if z["id"] == "z3")
        self.junto_cama = np.array(esc["junto_cama"])
        self.parada = max(self.d_dea - 1.3, 0.0)   # P3 se detiene frente al DEA y lo mira
        self.vista_final = self._vista_final(v)
        self._rumbo = None

    def _vista_final(self, v):
        """Celda libre del dormitorio con línea de vista a P1 en el piso (z3), lo más lejos posible (≤ 3 m)."""
        gr = v["grillas"][0]
        g, reg, libre = gr["g"], gr["reg"], gr["libre"]
        objetivo = np.array(self.z3["centro"])
        j = reg[int((objetivo[1] - g.y0) // 0.05), int((objetivo[0] - g.x0) // 0.05)]
        iy, ix = np.nonzero(libre & (reg == j))
        cx, cy = g.centro(ix, iy)
        mejor, dmax = None, 0.0
        for x, y in zip(cx[::3], cy[::3]):
            d = math.hypot(x - objetivo[0], y - objetivo[1])
            if not 1.4 <= d <= 3.0 or d <= dmax:
                continue
            ok = True
            for k in range(1, int(d / 0.04)):
                p = objetivo + (np.array([x, y]) - objetivo) * k / int(d / 0.04)
                if reg[int((p[1] - g.y0) // 0.05), int((p[0] - g.x0) // 0.05)] != j:
                    ok = False
                    break
            if ok:
                mejor, dmax = np.array([x, y]), d
        return mejor if mejor is not None else self.r3.en(self.r3.L - 1.5)

    def p3(self, t):
        t1 = self.parada / VEL
        if t < t1:
            return t * VEL, "camina"
        if t < t1 + T_TOMAR:
            return self.parada, "toma el DEA"
        d = self.parada + (t - t1 - T_TOMAR) * VEL
        return (min(d, self.r3.L), "camina") if d < self.r3.L else (self.r3.L, "llegó")

    def estado(self, t):
        tl = self.tl
        # P1: en la cama; con ayuda, lo bajan al piso junto a la cama (zona z3)
        a = np.clip((t - tl["t_bajar"]) / 3.0, 0, 1)
        zc = np.array(self.z3["centro"])
        xy = (1 - a) * self.cama_xy + a * zc
        z = (1 - a) * (self.tope + 0.17) + a * (self.z0 + 0.17)
        ang = (1 - a) * 0 + a * (self.z3["angulo_grados"] + 90)
        p1_pose = _pose(xy[0], xy[1], z, ang, eje_largo_y=True)
        # P2: camina y comprime de rodillas
        d2 = min(t * VEL, self.r2.L)
        llegado = t >= self.r2.L / VEL
        p2_xy = self.r2.en(d2)
        if llegado:
            ang_z = math.radians(self.z3["angulo_grados"])
            costado = np.array([-math.sin(ang_z), math.cos(ang_z)]) * 0.55
            p2_xy = (1 - a) * self.junto_cama + a * (zc + costado)
        bob = 0.035 * math.sin(2 * math.pi * 110 / 60 * t) if llegado else 0.0
        p2_pose = _pose(p2_xy[0], p2_xy[1], self.z0 + bob)
        # DEA: en la pared hasta que P3 lo toma; al llegar, en el piso junto a P1
        d3, accion3 = self.p3(t)
        if t < self.parada / VEL + T_TOMAR * 0.5:
            dx, dy = self.esc["dea"]["pos"][:2]
            dea_pose = _pose(dx, dy, self.z0 + 1.0)
        elif accion3 == "llegó":
            dea_pose = _pose(*(xy + np.array([-0.5, 0.35])), self.z0 + 0.17)
        else:
            dea_pose = None
        # cámara: la vista de P3; al llegar, se queda mirando a P1
        if accion3 != "llegó":
            cam = self.r3.en(d3)
            rumbo = self.r3.rumbo(d3)
            cabeceo = -12.0
            if accion3 == "toma el DEA":
                dx, dy = self.esc["dea"]["pos"][:2]
                rumbo = math.degrees(math.atan2(dy - cam[1], dx - cam[0]))
                cabeceo = -5.0
        else:
            cam = self.vista_final
            mira = 0.5 * (xy + zc)
            dist = max(float(np.linalg.norm(mira - cam)), 0.5)
            rumbo = math.degrees(math.atan2(mira[1] - cam[1], mira[0] - cam[0]))
            cabeceo = -math.degrees(math.atan2(OJOS_M - 0.4, dist))
        if self._rumbo is None:
            self._rumbo = rumbo
        dif = (rumbo - self._rumbo + 180) % 360 - 180
        self._rumbo += dif * 0.18
        return {"p1_pose": p1_pose, "p2_pose": p2_pose, "p2_rodillas": llegado and a > 0.5, "dea_pose": dea_pose,
                "cam_xy": (float(cam[0]), float(cam[1])), "cam_z": OJOS_M, "cam_rumbo": self._rumbo,
                "cam_cabeceo": cabeceo, "p1_xy": xy, "p2_xy": p2_xy, "p3_xy": self.r3.en(d3), "p3": accion3,
                "p2_llego": llegado, "bajado": a >= 1,
                "p2_visible": float(np.linalg.norm(np.asarray(p2_xy) - cam)) > 0.9}


# ---------------------------------------------------------------- plano

class Plano:
    def __init__(self, v, esc, ancho=330, alto=300):
        gr = v["grillas"][0]
        lib, reg = gr["libre"], gr["reg"]
        iy, ix = np.nonzero(lib)
        self.g = gr["g"]
        m = 6
        self.i0, self.i1 = max(ix.min() - m, 0), min(ix.max() + m, lib.shape[1] - 1)
        self.j0, self.j1 = max(iy.min() - m, 0), min(iy.max() + m, lib.shape[0] - 1)
        sub = lib[self.j0:self.j1 + 1, self.i0:self.i1 + 1]
        rsub = reg[self.j0:self.j1 + 1, self.i0:self.i1 + 1]
        img = np.zeros((*sub.shape, 3), np.uint8)
        img[:] = (24, 25, 29)
        img[rsub > 0] = (52, 55, 62)
        img[sub] = (84, 88, 98)
        borde = np.zeros_like(sub)
        borde[:-1] |= rsub[:-1] != rsub[1:]
        borde[:, :-1] |= rsub[:, :-1] != rsub[:, 1:]
        img[borde & (rsub > 0)] = (130, 134, 145)
        img = img[::-1]
        self.esc_px = min(ancho / img.shape[1], alto / img.shape[0])
        self.base = Image.fromarray(img).resize((int(img.shape[1] * self.esc_px), int(img.shape[0] * self.esc_px)),
                                                Image.NEAREST)
        self.v, self.esc = v, esc

    def px(self, xy):
        ix = (xy[0] - self.g.x0) / 0.05 - self.i0
        iy = (xy[1] - self.g.y0) / 0.05 - self.j0
        return ix * self.esc_px, (self.j1 - self.j0 + 1 - iy) * self.esc_px

    def dibujar(self, est):
        im = self.base.copy().convert("RGBA")
        d = ImageDraw.Draw(im, "RGBA")
        for z in self.v["zonas"]:
            if z["planta"] == 0:
                d.polygon([self.px(p) for p in z["esquinas"]], fill=(*COL["zona"], 90), outline=COL["zona"])
        d.line([self.px(p) for p in self.esc["rutas"]["P3"]], fill=(*COL["ruta"], 200), width=2)
        d.line([self.px(p) for p in self.esc["rutas"]["P2"]], fill=(*COL["P2"], 140), width=1)

        def punto(xy, color, r=5):
            x, y = self.px(xy)
            d.ellipse([x - r, y - r, x + r, y + r], fill=color, outline=(255, 255, 255))

        if est["dea_pose"] is not None:
            punto(est["dea_pose"][:2, 3], COL["DEA"], 4)
        punto(est["p1_xy"], COL["P1"], 6)
        punto(est["p2_xy"], COL["P2"])
        punto(est["p3_xy"], COL["P3"])
        return im


# ---------------------------------------------------------------- panel

def _caja(d, xy, titulo):
    x0, y0, x1, y1 = xy
    d.rounded_rectangle(xy, 8, fill=COL["caja"])
    d.text((x0 + 12, y0 + 8), titulo, font=FT["h"], fill=COL["texto"])


def _miles(x):
    return f"{x:,}".replace(",", ".")


def _envolver(texto, ancho):
    out = []
    for parrafo in texto.split("\n"):
        out += textwrap.wrap(parrafo, ancho, replace_whitespace=False, drop_whitespace=True) or [""]
    return out


class Panel:
    def __init__(self, esc, r, tl, checks, decision):
        self.esc, self.r, self.tl, self.checks, self.dec = esc, r, tl, checks, decision
        razon = (r.get("razonamiento") or "").strip()
        resp = (r.get("respuesta") or "").strip()
        self.texto = razon + ("\n\n— respuesta —\n" + resp if resp else "")
        tokens = max(r.get("tokens_salida") or 1, 1)
        self.chars_por_token = len(self.texto) / tokens
        self.cortado = r.get("fin") == "length"

    def visible(self, t):
        ts = t - self.tl["lectura_s"]
        if ts <= 0:
            return 0
        return int(ts * self.tl["tok_s"] * self.chars_por_token)

    @staticmethod
    def _lineas(d, x, y, texto, ancho, fuente, color, max_l, y_max, alto=17):
        """Escribe hasta max_l líneas; si no caben, la última termina en «…» (nunca se corta en silencio)."""
        ls = _envolver(texto, ancho)
        if len(ls) > max_l:
            ls = ls[:max_l]
            ls[-1] = ls[-1][:ancho - 1].rstrip() + "…"
        for l in ls:
            if y + alto > y_max:
                break
            d.text((x, y), l, font=fuente, fill=color)
            y += alto
        return y

    def coincide(self):
        lugar = (self.dec or {}).get("lugar_rcp") or {}
        return lugar.get("accion") == "bajar_al_piso" and lugar.get("zona") == "z3"

    def dibujar(self, im, t, est):
        d = ImageDraw.Draw(im)
        x0, w = PANEL_X + 14, ANCHO - PANEL_X - 28
        tl, esc = self.tl, self.esc
        # protocolo fijo
        _caja(d, (x0, 70, x0 + w, 228), "Protocolo fijo · código, sin LLM · decide en t = 0 s")
        filas = [
            (f"P2 comprime · llega a los {tl['t_comp']:.0f} s", est["p2_llego"], COL["P2"]),
            (f"P3 trae el DEA · llega a los {tl['t_dea']:.0f} s", est["p3"] == "llegó", COL["P3"]),
            ("P4 sin rol: su última posición es de hace 180 s", None, COL["suave"]),
            (f"{len(esc.get('avisos', []))} avisos automáticos: contactos y Notife (simulados), NOVA", None,
             COL["suave"]),
        ]
        if est["bajado"]:
            filas[0] = ("P2 comprime en el piso, junto a la cama", True, COL["P2"])
        for k, (txt, hecho, color) in enumerate(filas):
            y = 102 + 30 * k
            d.ellipse([x0 + 14, y + 5, x0 + 26, y + 17], fill=color)
            d.text((x0 + 36, y), txt, font=FT["t"], fill=COL["texto"] if hecho is not None else COL["suave"])
            if hecho is not None:
                d.text((x0 + w - 12, y), "listo" if hecho else "en camino", font=FT["s"],
                       fill=COL["ok"] if hecho else COL["suave"], anchor="ra")
        # orquestador: el razonamiento sale al ritmo medido; al decidir, la caja se achica
        n = self.visible(t)
        decidio = t >= tl["t_llm"]
        if t < tl["lectura_s"]:
            estado = f"leyendo la memoria del grafo ({self.r.get('tokens_prompt') or 0:,} tokens)…".replace(",", ".")
        elif not decidio:
            hechos = _miles(int((t - tl["lectura_s"]) * tl["tok_s"]))
            vel = f"{tl['tok_s']:.1f}".replace(".", ",")
            estado = f"pensando… {hechos} tokens a {vel} tok/s"
        else:
            estado = f"decidió a los {tl['t_llm']:.0f} s · {_miles(self.r.get('tokens_salida') or 0)} tokens"
            if self.cortado:
                estado += " · CORTADO por el tope de tokens"
        y_fin = 400 if decidio else 610
        _caja(d, (x0, 238, x0 + w, y_fin), "Orquestador · Qwen3.8-27B oficial (Kaggle 2×T4)")
        d.text((x0 + 12, 264), estado, font=FT["s"], fill=COL["ok"] if decidio and not self.cortado else COL["aviso"])
        d.text((x0 + w - 12, 264), "razonamiento real, sin editar", font=FT["s"], fill=COL["suave"], anchor="ra")
        vis = _envolver(self.texto[:n], 62)
        alto_l = 18
        caben = (y_fin - 10 - 290) // alto_l
        for k, linea in enumerate(vis[-caben:]):
            d.text((x0 + 12, 290 + k * alto_l), linea, font=FT["mono"], fill=(200, 202, 208))
        if 0 < n < len(self.texto) and (int(t * 3) % 2 == 0):
            k = min(len(vis), caben) - 1
            d.rectangle([x0 + 12, 290 + k * alto_l + 15, x0 + 20, 290 + k * alto_l + 17], fill=COL["texto"])
        # decisión y revisión del código
        y0 = y_fin + 10
        _caja(d, (x0, y0, x0 + w, ALTO - 14), "Decisión del orquestador y revisión del código")
        y_max = ALTO - 22
        if not decidio:
            self._lineas(d, x0 + 12, y0 + 36, "El protocolo no espera al LLM: las personas ya se mueven con las "
                         "instrucciones del código. Lo que proponga el orquestador pasa por esta revisión antes de "
                         "llegar a alguien.", 66, FT["s"], COL["suave"], 4, y_max)
            return
        y = y0 + 34
        dec = self.dec or {}
        lugar = dec.get("lugar_rcp") or {}
        if not dec:
            self._lineas(d, x0 + 12, y, "La respuesta no trae un JSON válido: no se aplica nada.", 66, FT["s"],
                         COL["rechazo"], 2, y_max)
            return
        y = self._lineas(d, x0 + 12, y, f"Lugar: {str(lugar.get('accion', '?')).replace('_', ' ')} · zona "
                         f"{lugar.get('zona', '?')} — {lugar.get('motivo', '')}", 66, FT["s"], COL["texto"], 3, y_max)
        if self.coincide():
            nota = (f"Coincide con lo que P2 y P3 ya habían hecho por el protocolo: P1 quedó en el piso a los "
                    f"{tl['t_bajar'] + 3:.0f} s, {tl['t_llm'] - tl['t_bajar'] - 3:.0f} s antes de esta decisión.")
        else:
            nota = "Distinto de lo que el protocolo ya hizo: queda como propuesta para quien coordina."
        y = self._lineas(d, x0 + 12, y, nota, 66, FT["s"], COL["aviso"], 2, y_max) + 2
        y = self._lineas(d, x0 + 12, y, "Ruta DEA: " + " → ".join(dec.get("ruta_dea") or ["(no propuso)"]), 66,
                         FT["s"], COL["texto"], 2, y_max) + 2
        roles = set(esc["plan"]["roles"].values())
        for m in dec.get("mensajes") or []:
            bloq = m.get("para") not in roles
            color = COL["rechazo"] if bloq else COL["suave"]
            y = self._lineas(d, x0 + 12, y, ("BLOQUEADO · " if bloq else "→ ") + f"{m.get('para')}: {m.get('texto')}",
                             70, FT["s"], color, 1, y_max)
        y += 6
        mostrados = int((t - tl["t_llm"]) / 1.6) + 1
        for estado_c, txt in self.checks[:mostrados]:
            if y + 17 > y_max:
                break
            d.ellipse([x0 + 12, y + 4, x0 + 22, y + 14], fill=COL[estado_c])
            y = self._lineas(d, x0 + 30, y, txt, 64, FT["s"], COL["texto"], 2, y_max) + 3


# ---------------------------------------------------------------- composición

def cuadro(t, fase, sim, e3d, plano, panel, tl, velocidad, cache):
    est = sim.estado(t)
    im = Image.new("RGB", (ANCHO, ALTO), COL["fondo"])
    clave = (round(est["cam_xy"][0], 3), round(est["cam_xy"][1], 3), round(est["cam_rumbo"], 2),
             round(est["cam_cabeceo"], 1), round(float(est["p2_pose"][2, 3]), 3), round(float(est["p1_pose"][2, 3]), 3),
             est["dea_pose"] is None, tuple(np.round(est["p2_xy"], 3)), tuple(np.round(est["p1_xy"], 3)),
             est["p2_rodillas"], est.get("p2_visible"))
    if cache.get("clave") != clave:
        cache["clave"], cache["img"] = clave, e3d.render(est)
    im.paste(cache["img"], (0, Y3D))
    d = ImageDraw.Draw(im, "RGBA")
    d.text((16, 16), "Simulación · paro en la casa HM3D 00861 · vista de P3 (trae el DEA)", font=FT["titulo"],
           fill=COL["texto"])
    reloj = f"t = {t:5.1f} s desde la alerta · video ×{velocidad:.0f}".replace(".", ",")
    if velocidad > 2:
        reloj = "avance rápido: solo falta el LLM · " + reloj
    d.text((ANCHO - 16, 20), reloj, font=FT["t"], fill=COL["suave"], anchor="ra")
    # plano
    pm = plano.dibujar(est)
    d.rounded_rectangle([V3D_W - pm.width - 26, Y3D + 10, V3D_W - 10, Y3D + 26 + pm.height], 8, fill=(10, 10, 12, 200))
    im.paste(pm, (V3D_W - pm.width - 18, Y3D + 18), pm)
    # rótulo de la vista
    txt = {"camina": "P3 camina hacia el DEA" if est["dea_pose"] is not None else "P3 lleva el DEA donde P1",
           "toma el DEA": "P3 toma el DEA", "llegó": "P3 llegó con el DEA"}[est["p3"]]
    if est["bajado"]:
        txt = "Entre P2 y P3 bajaron a P1 al piso · P2 comprime a 110/min"
    d.rounded_rectangle([14, Y3D + 12, 22 + d.textlength(txt, font=FT["t"]) + 12, Y3D + 44], 6, fill=(10, 10, 12, 190))
    d.text((26, Y3D + 17), txt, font=FT["t"], fill=COL["texto"])
    # línea de tiempo, proporcional al video (el tramo de avance rápido va punteado)
    y = Y3D + V3D_H + 22
    x0, x1 = 30, V3D_W - 30
    total = t_video(tl, tl["fin"])

    def xpos(ts):
        return x0 + (x1 - x0) * min(t_video(tl, ts) / total, 1)

    for a, b, vel in tramos(tl):
        if vel > 2:
            for xs in np.arange(xpos(a), xpos(b), 10):
                d.line([xs, y, min(xs + 5, xpos(b)), y], fill=(90, 92, 100), width=3)
            d.text(((xpos(a) + xpos(b)) / 2, y + 12), f"avance rápido ×{vel:.0f}", font=FT["s"], fill=COL["suave"],
                   anchor="mt")
        else:
            d.line([xpos(a), y, xpos(b), y], fill=(70, 72, 80), width=3)

    def marca(ts, texto, color, arriba):
        xm = xpos(ts)
        d.line([xm, y - 8, xm, y + 8], fill=color, width=3)
        d.text((xm, y - 12 if arriba else y + 12), texto, font=FT["s"], fill=color, anchor="mb" if arriba else "mt")

    marca(0, "alerta", COL["P1"], True)
    marca(tl["t_comp"], f"compresiones {tl['t_comp']:.0f} s", COL["P2"], False)
    marca(tl["t_dea"], f"DEA {tl['t_dea']:.0f} s", COL["P3"], True)
    marca(tl["t_bajar"] + 3, f"P1 al piso {tl['t_bajar'] + 3:.0f} s", COL["P1"], False)
    marca(tl["t_llm"], f"decisión del Qwen {tl['t_llm']:.0f} s", COL["ok"], False)
    xc = xpos(t)
    d.ellipse([xc - 6, y - 6, xc + 6, y + 6], fill=COL["texto"])
    panel.dibujar(im, t, est)
    if fase == "intro":
        _tarjeta(im, ["Simulación de un paro cardíaco",
                      "P1 pierde el pulso acostado en la cama del dormitorio 1.",
                      "Protocolo fijo en código + orquestador Qwen3.8-27B (pesos oficiales, en Kaggle).",
                      "El razonamiento que vas a ver es el real del modelo, sin editar.",
                      "Personas = marcadores; rutas y distancias = el piso del escaneo HM3D."])
    return im


def _tarjeta(im, lineas, alfa=215):
    d = ImageDraw.Draw(im, "RGBA")
    d.rectangle([0, Y3D, V3D_W, Y3D + V3D_H], fill=(8, 8, 10, alfa))
    y = Y3D + 230
    for k, l in enumerate(lineas):
        f = FT["grande"] if k == 0 else FT["medio"]
        d.text((V3D_W / 2, y), l, font=f, fill=COL["texto"] if k == 0 else (210, 212, 218), anchor="mm")
        y += 64 if k == 0 else 40


def tramos(tl):
    """Reloj del video por tramos: ×2 mientras pasa la acción, rápido (con el factor a la vista) mientras solo falta
    el LLM, ×1 para leer la verificación. Devuelve [(t_sim_inicio, t_sim_fin, velocidad)]."""
    a = tl["t_dea"] + 10
    out = [(0.0, min(a, tl["t_llm"]), 2.0)]
    if tl["t_llm"] > a:
        espera = tl["t_llm"] - a
        out.append((a, tl["t_llm"], max(2.0, espera / 20.0)))   # la espera dura ~20 s de video
    out.append((tl["t_llm"], tl["fin"], 1.0))
    return [(x0, x1, v) for x0, x1, v in out if x1 > x0]


def t_video(tl, t):
    """Segundos de video (sin la intro) en que se muestra el instante t de la simulación."""
    out = 0.0
    for a, b, vel in tramos(tl):
        out += (min(max(t, a), b) - a) / vel
    return out


def _cuenta(checks):
    n = {e: sum(c[0] == e for c in checks) for e in ("ok", "aviso", "rechazo")}
    plural = {"aviso": "avisos", "rechazo": "rechazos"}
    return ", ".join([f"{n['ok']} ok"] + [f"{n[e]} {e if n[e] == 1 else plural[e]}" for e in ("aviso", "rechazo")])


def cierre(im, tl, checks, decision, r, rapido=None):
    """Tarjeta final. `rapido` = (respuesta sin pensar, sus checks); su latencia se mide con el prompt ya en caché,
    así que en frío se le suma la lectura del prompt medida en el modo pensar."""
    lugar = (decision or {}).get("lugar_rcp") or {}
    lineas = ["Qué pasó",
              f"Protocolo (código, sin LLM): compresiones a los {tl['t_comp']:.0f} s, DEA a los {tl['t_dea']:.0f} s, "
              f"P1 en el piso a los {tl['t_bajar'] + 3:.0f} s.",
              f"Qwen pensando decidió a los {tl['t_llm']:.0f} s ({_miles(r.get('tokens_salida') or 0)} tokens): "
              f"{str(lugar.get('accion', '?')).replace('_', ' ')} en {lugar.get('zona', '?')}.",
              f"Revisión del código: {_cuenta(checks)}."]
    if rapido:
        rr, ch = rapido
        frio = rr["segundos"] + (tl["lectura_s"] if (rr.get("tokens_cache") or 0) > 0 else 0)
        lineas.append(f"Sin pensar: ~{frio:.0f} s en frío ({rr['segundos']:.0f} s con el prompt ya leído) · {_cuenta(ch)}.")
    lineas.append("Para lo urgente, el LLM llega tarde: orquesta alrededor y la acción crítica no lo espera.")
    _tarjeta(im, lineas, alfa=225)


def generar(solo_cuadros=False):
    import imageio_ffmpeg
    from orquestador import demo
    esc, v, resp = cargar()
    r = resp.get("pensar")
    if r is None:
        sys.exit("falta resultados/demo_orquestador/respuestas.jsonl con el modo «pensar» (python -m orquestador.demo kaggle)")
    checks, decision = demo.validar(esc, r["respuesta"], v["arbol"])
    rr = resp.get("sin_pensar")
    rapido = (rr, demo.validar(esc, rr["respuesta"], v["arbol"])[0]) if rr else None
    tl = linea_de_tiempo(esc, r, checks)
    velocidad = 2.0
    sim = Simulacion(esc, v, tl)
    e3d, plano, panel = Escena3D(esc, v), Plano(v, esc), Panel(esc, r, tl, checks, decision)
    cache = {}
    salida = demo.SALIDA
    if solo_cuadros:
        instantes = [0.0, 6.0, sim.parada / VEL + 1, tl["t_dea"] + 1, tl["t_dea"] + 8, 150.0, tl["t_llm"] + 2,
                     tl["fin"] - 0.1]
        for k, t in enumerate(instantes):
            sim._rumbo = None   # sin cuadros intermedios, el suavizado del giro no alcanza a converger
            vel = next((v_ for a_, b_, v_ in tramos(tl) if a_ <= t < b_), 1.0)
            im = cuadro(t, "intro" if k == 0 else "sim", sim, e3d, plano, panel, tl, vel, cache)
            im.save(salida / f"cuadro_{k}.png")
        cierre(im, tl, checks, decision, r, rapido)
        im.save(salida / "cuadro_cierre.png")
        print("cuadros en", salida)
        return
    archivo = salida / "demo_orquestador.mp4"
    w = imageio_ffmpeg.write_frames(str(archivo), (ANCHO, ALTO), fps=FPS, codec="libx264", quality=8,
                                    pix_fmt_out="yuv420p", macro_block_size=8)
    w.send(None)
    n_intro, n_cierre = int(INTRO_S * FPS), int(CIERRE_S * FPS)
    n_sim = 0
    for k in range(n_intro):
        w.send(np.asarray(cuadro(0.0, "intro", sim, e3d, plano, panel, tl, 2.0, cache)).tobytes())
    ultimo = None
    for x0, x1, vel in tramos(tl):
        n = int(round((x1 - x0) / vel * FPS))
        for k in range(n):
            t = x0 + k / FPS * vel
            ultimo = cuadro(t, "sim", sim, e3d, plano, panel, tl, vel, cache)
            w.send(np.asarray(ultimo).tobytes())
            if (n_sim + k) % (FPS * 5) == 0:
                print(f"  t = {t:5.1f} s de {tl['fin']:.0f} (×{vel:.1f})", flush=True)
        n_sim += n
    im = ultimo.copy()
    cierre(im, tl, checks, decision, r, rapido)
    for k in range(n_cierre):
        w.send(np.asarray(im).tobytes())
    w.close()
    print(archivo, f"{(n_intro + n_sim + n_cierre) / FPS:.0f} s de video")
    return archivo


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m orquestador.video_demo")
    ap.add_argument("--cuadros", action="store_true")
    a = ap.parse_args(argv)
    generar(a.cuadros)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
