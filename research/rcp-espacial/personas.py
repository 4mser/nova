"""Gemelos de las personas y monitor de sus signos vitales. Sin redes: solo reglas.

Cada persona (P1, P2...) tiene un gemelo con su posición en el mundo de la ronda (marco del piso de
estado_mundo.py) y sus signos vitales. Los mensajes siguen el contrato de NOVA v1
(nova/nave/estacion/CONTRATO.md: `medicion` y `evento`) más dos agregados propuestos, que hay que acordar con
el equipo de NOVA:

- evento `perdida_pulso`: el contrato acepta pulso de 20 a 250 lpm y descarta lo demás, así que un pulso 0 nunca
  llegaría como alerta. El reloj avisa la pérdida de pulso como evento, con su calidad.
- tipo `posicion`: {"tipo":"posicion","trip":"P1","pos":[x,y,z],"marco":"piso","fuente":"video","incert_m":0.3,
  "postura":"acostado"}. Un reloj no sabe dónde está en la nube: la posición sale de la cámara (o de anclas UWB).

Las reglas del monitor son las de MonitorSalud de NOVA (vuelo/Nova/Components/MonitorSalud/MonitorSalud.cpp):
rango plausible, calidad < 0,5 no alerta, subir de nivel es inmediato, bajar exige 10 s seguidos y un sensor que
calla 120 s pasa a SIN_DATO. Diseño completo: docs/diseno_personas_aviso.md.
"""
import math
import time
from dataclasses import dataclass, field

# rango plausible y unidad del contrato de NOVA v1
RANGO = {"pulso": (20, 250, "lpm"), "spo2": (50, 100, "%"), "fr": (4, 60, "rpm"), "temp": (30, 43, "C")}
# umbrales de partida de NOVA (MonitorSalud.fpp): (atención, aviso) por arriba y por abajo; None = no aplica
UMBRALES = {
    "pulso": dict(alto=(110, 140), bajo=(45, 35)),
    "spo2": dict(alto=None, bajo=(94, 90)),
    "fr": dict(alto=(24, 30), bajo=(10, 8)),
    "temp": dict(alto=(38.0, 39.5), bajo=(35.5, 35.0)),
}
ORDEN = {"sin_dato": 0, "normal": 1, "atencion": 2, "aviso": 3}
CALIDAD_MIN = 0.5
SEGUNDOS_PARA_BAJAR = 10
SEGUNDOS_SIN_DATOS = 120


@dataclass
class Gemelo:
    id: str
    rol: str = "desconocido"            # paciente, ayudante o desconocido
    pos: tuple | None = None            # metros, marco del piso de la ronda
    pos_fuente: str | None = None       # video, uwb, manual o simulado
    incert_m: float | None = None
    postura: str | None = None          # de pie, sentado, acostado
    t_pos: float | None = None
    pos_ligada: bool = True             # False: el video duda de quién es; la pos es solo «última conocida»
    pos_vigente: bool = True            # False al confirmar la identidad, hasta la próxima posición: la de antes
                                        # de la duda puede ser de otra persona (no compara relojes)
    vitales: dict = field(default_factory=dict)    # sensor -> {valor, calidad, t}
    nivel: dict = field(default_factory=dict)      # sensor -> sin_dato, normal, atencion, aviso
    estado: str = "normal"              # normal, atencion, aviso, sospecha_paro, o sin_dato (todos los sensores callaron)
    _baja_desde: dict = field(default_factory=dict)
    _avisado_sin_datos: dict = field(default_factory=dict)
    _alerta_abierta: dict = field(default_factory=dict)   # sensor -> hubo alerta sin su vuelta_normal

    def resumen(self):
        return dict(id=self.id, rol=self.rol, pos=list(self.pos) if self.pos else None, pos_fuente=self.pos_fuente,
                    incert_m=self.incert_m, postura=self.postura, t_pos=self.t_pos, estado=self.estado,
                    vitales={k: v["valor"] for k, v in self.vitales.items()}, nivel=dict(self.nivel))


def _num(x):
    """Número finito como float, o None (texto, None, NaN, inf, enteros gigantes)."""
    try:
        v = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def clasificar(sensor, v):
    """Igual que MonitorSalud::clasificar: primero el nivel de aviso, después el de atención (con <= y >=)."""
    u = UMBRALES.get(sensor)
    if not u:
        return "normal"
    alto, bajo = u["alto"], u["bajo"]
    if (alto and v >= alto[1]) or (bajo and v <= bajo[1]):
        return "aviso"
    if (alto and v >= alto[0]) or (bajo and v <= bajo[0]):
        return "atencion"
    return "normal"


class Monitor:
    def __init__(self):
        self.gemelos = {}
        self.descartados = 0

    def gemelo(self, trip):
        if trip not in self.gemelos:
            self.gemelos[trip] = Gemelo(trip)
        return self.gemelos[trip]

    def procesar(self, msg, ahora=None):
        """Un mensaje del contrato -> lista de eventos (alerta, vuelta_normal, sospecha_paro). Nunca lanza."""
        if not isinstance(msg, dict) or not isinstance(msg.get("trip"), str):
            return []
        try:
            t = self._reloj(msg.get("t"), ahora)
            if t is None:
                return []
            tipo = msg.get("tipo")
            if tipo == "medicion":
                return self._medicion(msg, t)
            if tipo == "evento":
                return self._evento(msg, t)
            if tipo == "posicion":
                return self._posicion(msg, t)
        except (TypeError, ValueError, KeyError, OverflowError, AttributeError):
            return []
        return []

    @staticmethod
    def _reloj(t_ms, ahora):
        """Segundos del mensaje. Sin t se usa `ahora` (o la hora real); un t más de 2 s en el futuro respecto de
        `ahora` (reloj del dispositivo adelantado) se cambia por `ahora`. None si el t no es un número finito."""
        ahora = _num(ahora)
        if t_ms is None:
            return ahora if ahora is not None else time.time()
        t = _num(t_ms)
        if t is None:
            return None
        t /= 1000.0
        if ahora is not None and t > ahora + 2.0:
            return ahora
        return t

    def _medicion(self, msg, t):
        sensor, valor = msg["sensor"], _num(msg["valor"])
        if valor is None:
            return []
        if sensor not in RANGO or msg.get("unidad", RANGO[sensor][2]) != RANGO[sensor][2]:
            return []
        lo, hi, _ = RANGO[sensor]
        if not lo <= valor <= hi:
            self.descartados += 1
            return []
        calidad = _num(msg.get("calidad", 1.0))
        if calidad is None:
            return []
        g = self.gemelo(msg["trip"])         # la persona existe aunque la lectura no sirva
        if not (calidad >= CALIDAD_MIN):           # mal contacto o mucho movimiento: no se usa para alertar
            return []
        g.vitales[sensor] = dict(valor=valor, calidad=calidad, t=t)
        g._avisado_sin_datos[sensor] = False
        medido, antes = clasificar(sensor, valor), g.nivel.get(sensor, "sin_dato")
        nuevo = medido
        hay_alerta = antes in ("atencion", "aviso")
        if hay_alerta and ORDEN[medido] < ORDEN[antes]:
            desde = g._baja_desde.setdefault(sensor, t)
            if t - desde < SEGUNDOS_PARA_BAJAR:
                nuevo = antes
            else:
                g._baja_desde.pop(sensor, None)
        else:
            g._baja_desde.pop(sensor, None)
        g.nivel[sensor] = nuevo
        self._estado(g)
        base = dict(trip=g.id, sensor=sensor, valor=valor, t=t)
        if nuevo in ("atencion", "aviso"):
            g._alerta_abierta[sensor] = True
            if nuevo != antes:
                return [dict(tipo="alerta", nivel=nuevo, **base)]
        if nuevo == "normal" and g._alerta_abierta.get(sensor):
            g._alerta_abierta[sensor] = False
            return [dict(tipo="vuelta_normal", nivel=nuevo, **base)]
        return []

    def _evento(self, msg, t):
        calidad = _num(msg.get("calidad", 1.0))
        if msg.get("evento") != "perdida_pulso" or calidad is None or not (calidad >= CALIDAD_MIN):
            return []
        g = self.gemelo(msg["trip"])
        if g.estado == "sospecha_paro":
            return []
        g.estado = "sospecha_paro"
        return [dict(tipo="sospecha_paro", trip=g.id, t=t)]

    def _posicion(self, msg, t):
        pos = msg["pos"]
        if msg.get("marco", "piso") != "piso" or len(pos) != 3:
            return []
        coords = tuple(_num(v) for v in pos)
        if None in coords:
            return []
        g = self.gemelo(msg["trip"])
        if not g.pos_ligada:                         # identidad dudosa: esta posición puede ser de otra persona
            return []
        if g.t_pos is not None and t < g.t_pos:      # llegó atrasado: ya hay una posición más nueva
            return []
        g.pos, g.pos_vigente = coords, True
        g.t_pos, g.pos_fuente = t, msg.get("fuente")
        postura = msg.get("postura")
        g.incert_m, g.postura = _num(msg.get("incert_m")), postura if isinstance(postura, str) else None
        return []

    def descartar(self, trip, ahora=None):
        """Una persona confirma que la sospecha de paro fue falsa alarma. Sin evento automático (protocolo NOVA)."""
        g = self.gemelos.get(trip)
        if g is None or g.estado != "sospecha_paro":
            return []
        g.estado = "normal"
        self._estado(g)
        return [dict(tipo="descartado", trip=trip, t=self._ahora(ahora))]

    def identidad_dudosa(self, trip, ahora=None):
        """El seguimiento por video duda de quién es quién (dos personas que se cruzan): la posición deja de estar
        ligada a este gemelo y se ignoran sus mensajes de posición hasta `confirmar_identidad`. La última posición
        queda como «última conocida» y aviso.py la trata como vieja. Las mediciones y eventos del reloj siguen
        valiendo: el paro es de quien lleva el reloj, solo no se sabe dónde está."""
        g = self.gemelo(trip)
        if not g.pos_ligada:
            return []
        g.pos_ligada = False
        return [dict(tipo="identidad_dudosa", trip=trip, t=self._ahora(ahora))]

    def confirmar_identidad(self, trip, ahora=None):
        """Una persona o el seguimiento confirma quién es: la posición vuelve a aceptarse desde el próximo mensaje."""
        g = self.gemelos.get(trip)
        if g is None or g.pos_ligada:
            return []
        g.pos_ligada, g.pos_vigente = True, False
        return [dict(tipo="identidad_confirmada", trip=trip, t=self._ahora(ahora))]

    def activar_a_mano(self, trip, ahora=None, quien=None):
        """Botón de aviso a mano, para cuando fallan el sensor o la cámara. Deja al gemelo (se crea si no existe) en
        sospecha_paro, igual que una pérdida de pulso; `descartar` lo levanta. Siempre devuelve el evento: queda
        registrado quién apretó el botón aunque ya hubiera una sospecha."""
        g = self.gemelo(trip)
        g.estado = "sospecha_paro"
        return [dict(tipo="aviso_manual", trip=trip, quien=quien, t=self._ahora(ahora))]

    @staticmethod
    def _ahora(ahora):
        t = _num(ahora)
        return t if t is not None else time.time()

    def _estado(self, g):
        if g.estado == "sospecha_paro":        # solo una persona lo levanta (protocolo), no una lectura
            return
        con_dato = [ORDEN[n] for n in g.nivel.values() if n != "sin_dato"]
        if g.nivel and not con_dato:           # tiene sensores y todos callaron: no es «normal», es no saber
            g.estado = "sin_dato"
            return
        g.estado = {3: "aviso", 2: "atencion"}.get(max(con_dato, default=1), "normal")

    def revisar(self, ahora):
        """Sensores que reportaron y callaron SEGUNDOS_SIN_DATOS pasan a sin_dato (se avisa una vez)."""
        eventos = []
        for g in self.gemelos.values():
            for sensor, v in g.vitales.items():
                if not g._avisado_sin_datos.get(sensor) and ahora - v["t"] >= SEGUNDOS_SIN_DATOS:
                    g._avisado_sin_datos[sensor] = True
                    g.nivel[sensor] = "sin_dato"
                    self._estado(g)
                    eventos.append(dict(tipo="sin_datos", trip=g.id, sensor=sensor, segundos=ahora - v["t"], t=ahora))
        return eventos
