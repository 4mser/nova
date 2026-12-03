# Personas y aviso: diseño de la v0 (para el 7-12-2026)

Estado: DISEÑO, con OK de Benja al plan el 26-11-2026. Las etiquetas de estado son las de los planos de NOVA Station
(EN USO, MEDIDO, SIMULADO, DISEÑO, PLAN). La versión del 7-12 es «más arcaica» que la final, pero tiene la misma idea:
el mundo por un lado, las personas por otro, y un generador de problemas que avisa como NOVA.

## 1. Dos velocidades

| Capa | Fuente | Velocidad | Dónde corre | Estado |
|---|---|---|---|---|
| Mundo físico: nube, etiquetas, grilla de 5 cm, zonas, grafo | fotos guiadas | una vez por ronda | Kaggle (redes) + PC (geometría) | EN USO |
| Gemelos de las personas: posición, postura, vitales | reloj + cámara en vivo | 1 Hz los vitales, 1–30 Hz la posición | reloj, celular o estación; el PC sin redes | DISEÑO |
| Monitor | mensajes de los gemelos | a cada mensaje | PC, reglas fijas | DISEÑO |
| Generador de problemas y aviso | mundo + gemelos + evento | se recalcula siempre; en el paro solo se vuelve a comprobar | PC, código (sin LLM en la v0) | DISEÑO |

## 2. El mundo sin personas (fotos)

- Mask2Former va primero. La máscara de personas (clase ADE `person`) se agranda 3 px a 384×384, unos 6 px a lo ancho
  y 8 px a lo alto en 768×1024.
- MoGe-2 recibe la foto con la máscara rellena de gris 127. La prueba A/B compara gris contra relleno Telea de OpenCV,
  que es clásico y no usa red, sobre 4 fotos con piso bueno y siluetas sintéticas.
- Todo punto dentro de la máscara agrandada se descarta. Sus celdas quedan «desconocidas», nunca «libres».
- Huella del paciente (EN USO desde el 26-11, `estado_mundo.py`): el piso que tapa un paciente acostado en el piso no se
  exporta como libre, pero su propia zona de RCP sí puede usarlo («hazle la RCP ahí mismo»).

## 3. Mensajes (contrato de NOVA v1, `nova/nave/estacion/CONTRATO.md`)

Se usan tal cual los tipos `medicion` y `evento` del contrato. `trip` identifica a la persona (`P1`, `P2`…). Dos
agregados propuestos, que hay que acordar con el equipo de NOVA:

- Evento nuevo `perdida_pulso`: el contrato acepta pulso de 20 a 250 lpm, y el monitor de NOVA descarta lo que cae fuera.
  Un pulso 0 nunca llegaría como alerta, así que el reloj avisa la pérdida de pulso como evento, con su `calidad`.
- Tipo nuevo `posicion`:
  `{"v":1,"tipo":"posicion","est":"camara-1","t":1764160000000,"trip":"P1","pos":[1.2,2.4,0.0],"marco":"piso","fuente":"video","incert_m":0.3,"postura":"acostado"}`
  - `marco: "piso"` es el marco del mundo: metros, z hacia arriba y origen en el piso.
  - `fuente` puede ser `video`, `uwb`, `manual` o `simulado`.
  - `postura` puede ser `de pie`, `sentado`, `acostado` o `null`.

Un reloj no sabe dónde está en la nube. La app de NOVA lo lee por Health Connect (no es en vivo) o por la difusión BLE
del pulso; ningún modelo da su posición. La posición sale de la cámara: el reloj se asocia a la persona que la cámara
sigue (al iniciar sesión con NFC o QR, como en la tablet de NOVA Station). La otra opción son anclas UWB en la pieza.

## 4. El gemelo de cada persona

`id`, `rol` (`paciente`, `ayudante` o `desconocido`), `pos`, `pos_fuente`, `incert_m`, `postura`, `t_pos`, los
vitales con `valor`, `calidad` y `t`, el nivel de cada sensor y el estado general (`normal`, `atencion`, `aviso` o
`sospecha_paro`).

## 5. El monitor: las reglas de MonitorSalud de NOVA (`MonitorSalud.cpp`, `umbrales.md`)

- Rango plausible del contrato. Lo que cae fuera se descarta.
- Una lectura con `calidad < 0,5` no alerta.
- Subir de nivel es inmediato. Bajar exige 10 s seguidos en el nivel menor.
- Un sensor que reportó y calla 120 s pasa a SIN_DATO.
- Umbrales de partida (atención / aviso): pulso ≥110 o ≤45 / ≥140 o ≤35; SpO₂ <94 / <90; FR ≥24 o ≤10 / ≥30 o ≤8.
- Paro: un `perdida_pulso` con `calidad ≥ 0,5` pasa al gemelo a `sospecha_paro` al instante.
  - La alerta sale de inmediato. En NOVA el aviso es «siempre, de inmediato».
  - Las compresiones parten solo después de preguntarle a quien está cerca si la persona no responde y no respira con
    normalidad. Es el primer paso del protocolo de NOVA.

## 6. El generador de problemas (estructura de ContextMatters, arXiv 2506.15828)

En la v0 el generador es código y no un LLM: tarda milisegundos y no decide nada clínico. El dominio es fijo y está
escrito a mano.

- Entradas: el estado del mundo (zonas, objetos, peligros, grafo), los gemelos, la posición del DEA (si se conoce; NOVA
  Station lleva uno) y el evento.
- Problema: los objetos son el paciente, los ayudantes con posición, el DEA y la zona. Los hechos son dónde está cada
  uno y qué tan lejos queda.
- Meta G0: llamar al 131, comprimir al paciente y traer el DEA.
- Resolver: asignar roles minimizando el tiempo hasta la primera compresión y después el tiempo hasta que llega el DEA.
  Se camina a 1,2 m/s. Se prueban todas las asignaciones, porque son pocas personas.
- Comprobar contra el grafo: cada rol tiene que apuntar a una persona con posición fresca (menos de 5 s) y a nodos que
  existan.
- Relajar, de a un escalón:
  - Sin DEA conocido, G1 = 131 y compresiones.
  - Sin ayudantes ubicados, G2 = 131, contactos y aviso general por voz.
  - Sin posición del paciente, G3 = 131, contactos y «busquen a P1».
- Lugar: si el paciente está en el piso firme, se comprime ahí mismo. Si está en una cama o un sofá, se lo baja a la zona
  más cercana solo si alguien puede hacerlo sin demorar las compresiones.
- Plan de contingencia: se recalcula con cada cambio mientras todos están bien. En el paro solo se vuelve a comprobar.

## 7. ¿Hay que saber dónde están las personas a las que se les avisa?

- **En la pieza o el edificio, sí.** Su posición decide quién comprime (el que llega antes) y quién trae el DEA (el que
  hace el camino DEA → paciente más corto). También permite decirle a cada uno hacia dónde ir, no avisarle al propio
  paciente y comprobar que llegaron. Sin posición solo queda un aviso general.
- **Lejos (131, contactos), no.** Ellos necesitan la ubicación del paciente (dirección y lugar en la pieza) y su estado.

## 8. Canales de comunicación (pedido de Benja del 26-11: la tecnología de Bárbara Lara, por ahora Notife)

| Tramo | Canal | Sentido | Estado |
|---|---|---|---|
| Reloj → celular | BLE: difusión del pulso en vivo o Health Connect (no en vivo), como en la app de NOVA | sube | EN USO en NOVA |
| Celular o estación → central (PC) | red local o USB: UDP 50050 con el contrato de NOVA, o `adb reverse` como hoy | sube | EN USO en NOVA / en rcp-espacial |
| Central → personas cercanas y comunidad, sin internet ni red celular | **Notife / SIE** (Barbarita Lara, Emercom): el mensaje va cifrado en audio de alta frecuencia por la radio FM y el celular lo decodifica con el micrófono o con su radio interna, sin SIM | baja, de uno a muchos | PLAN: sin API pública conocida, requiere acuerdo con Emercom |
| Central → 131 y contactos | teléfono o datos, si hay red | baja | simulado en la v0 |
| Central → NOVA | UDP 50050, evento `sospecha_paro` | baja | DISEÑO |

Lo que esto implica:

- **Notife difunde, no apunta.** Llega a todos los que están en el alcance de la radio, pero no puede mandarle una
  instrucción a una persona en particular ni confirmar que la recibió.
- **Las posiciones siguen siendo necesarias.** Para elegir quién comprime y quién trae el DEA se necesita saber dónde está
  cada persona, y eso sale del reloj más la cámara por el canal de subida. Notife no sube datos.
- **El mensaje de Notife tiene que ser corto y decir dónde.** No hay cifras públicas de su capacidad, así que la v0 lo
  limita a 160 caracteres, con el lugar y lo que hay que hacer.
- **En la v0 el canal es simulado.** La central arma el mensaje y lo registra como «enviado por Notife (simulado)».

Fuentes:
- [Notife: la app que permite enviar mensajes sin señal ni internet (2018)](https://www.notife.com/app-que-permite-enviar-mensajes-en-caso-de-catastrofe-sin-senal-telefonica-ni-internet)
- [InvestChile (2019)](https://blog.investchile.gob.cl/2026/app-emergencias-dispositivos-samsung-google?hsLang=en): S!E todavía no estaba en uso en Chile; la integración con Samsung y Google aparece en futuro.
- [MIT Innovators Under 35](https://www.innovatorsunder35.com/the-list/barbarita-lara/)

## 9. Lo que no entra en la v0

- No hay LLM en la emergencia. El LLM (relajaciones abiertas, ContextMatters completo) queda para después.
- No hay modelo de cuerpo completo (Human3R, OnlineHMR, SAM 3D Body).
- No se sigue con video lo que cambia en el mundo: si se movió una silla, se pide confirmar el espacio.
