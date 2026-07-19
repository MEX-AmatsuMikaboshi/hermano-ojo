# FASE 4 — SESIÓN 1: Puente UI y esqueleto funcional (sin estética)

> **Fecha:** 14/07/2026 · **Hardware:** i5-8250U, 16 GB, CPU-only.
> Sesión 1 de 3. Objetivo: puente Python↔JS + esqueleto funcional. La estética
> (CSS, ventana sin bordes, always-on-top, etc.) queda para la Sesión 2 — esta
> ventana es DELIBERADAMENTE fea (HTML plano).

---

## 1. Research previo (verificado contra lo instalado, no asumido)

- **pywebview 6.2.1** (no estaba instalado; se agregó a `requirements_voz.txt`).
- **Backend `edgechromium`** confirmado disponible: WebView2 Runtime de Microsoft
  Edge presente en el equipo (`150.0.4078.65`, vía registro de Windows).
- Firmas reales confirmadas por inspección (`inspect.signature`), no de memoria:
  `webview.create_window(title, url=None, html=None, js_api=None, width=800,
  height=600, ..., frameless=False, on_top=False, ...)`,
  `webview.start(func=None, args=None, ..., gui=None, ...)`,
  `Window.expose(*functions)`, `Window.evaluate_js(script, callback=None)`.
- **Prueba en vivo (ventana oculta, auto-cierra, sin intervención humana):**
  `evaluate_js()` llamado 5 veces desde un HILO DE FONDO (no el principal) con
  el backend `edgechromium` — sin excepciones, valor final correcto. Confirma
  que el push de eventos Python→JS desde los hilos de voz es seguro.
- **`ollama ps` reveló que `keep_alive="60m"` ya estaba fijado desde la Fase 1**
  (`router/clasificador.py`) — no había que agregarlo. El problema real medido:
  tras ~60 min sin uso el modelo se descarga, y la carga fría en este equipo
  toma **~78–102 s** (medido 3 veces: 77.8 s, 101.8 s con contención de fondo).
  Una vez cargado, las órdenes caen a **~10–14 s** estables. La varianza
  29–87 s reportada en la validación de S3 es exactamente esto: cold-load, no
  el mecanismo de delegación.

## 2. E1 — Warm-up de Ollama (no "agregar keep_alive": ya existía)

`voz/asistente.py::calentar_motor()` fuerza la carga del modelo ANTES de
anunciar "listo" (dentro de `preparar_dependencias()`), para que el costo de
la carga fría caiga en el arranque —oculto, mientras Gabriel todavía no ha
dado su primera orden— y no en su primera orden real.

**Medido, con el modelo forzado a descargarse antes de cada escenario
(`keep_alive:0` vía `/api/generate`) para una comparación limpia:**

| Escenario | Latencia |
|---|---|
| **SIN** warm-up: 1ª orden real de Gabriel (carga fría) | **101.8 s** |
| **CON** warm-up: costo de `calentar_motor()` en el arranque (oculto) | 89.8 s |
| **CON** warm-up: 1ª orden real de Gabriel (modelo ya caliente) | **13.6 s** |
| CON warm-up: 2ª orden | 14.1 s |
| CON warm-up: 3ª orden | 13.5 s |

El warm-up no reduce el costo total de la carga fría (sigue costando ~90 s en
algún momento) — lo **mueve** del "primera orden de Gabriel" al "arranque del
programa", que es exactamente el objetivo de E1.

## 3. E2 — Módulo `ui/` con puente pywebview

### Arquitectura

```
voz/asistente.py::ejecutar_bucle()  <-- MISMO código para consola Y ventana
        |
        +-- notificador.notificar(tipo, datos)  (agregado, no altera lógica)
                    |
                    +-- consola: sin suscriptores -> no-op (comportamiento S3 intacto)
                    +-- ui/ventana.py: suscrito -> window.evaluate_js(...) (cross-thread, verificado)
                                              |
                                       ui/index.html: window._recibirEvento(ev) -> pinta el feed
```

- **`voz/notificador.py`** (nuevo): pub-sub (`suscribir`/`notificar`) + el
  mecanismo de "primera respuesta gana" (`registrar_espera_entrada` /
  `responder_entrada`) + `PROCESANDO` (lock: una orden, voz o UI, a la vez).
  Un suscriptor que LANZA se ignora (try/except) — la UI nunca puede tumbar
  el hilo de voz.
- **Hooks agregados** (aditivos, cero cambio de condición) en `orquestador.py`:
  `notificar("procesando"|"gateado"|"clarificacion"|"tarea_en_fondo"|"anuncio", ...)`.
  En `captura.py`: `capturar_una_orden(..., on_inicio=None)` — parámetro opcional
  nuevo, default `None` preserva el comportamiento anterior byte a byte.
- **`voz/asistente.py`:** el loop de S3 se extrajo a `ejecutar_bucle()` para que
  consola y ventana compartan EXACTAMENTE el mismo código (no hay dos
  implementaciones del bucle). `main()` solo decide, según
  `config_voz.json:"ui"`, si llama a `ejecutar_bucle()` directo (consola) o a
  `ui/ventana.py::arrancar_con_ventana()` (con ventana, que internamente
  también llama a `ejecutar_bucle()` en un hilo aparte).
- **`ui/ventana.py`** (nuevo): crea la ventana, suscribe el reenvío de eventos
  vía `evaluate_js`, arranca `ejecutar_bucle` en un hilo. Si la ventana se
  cierra, el hilo de voz SIGUE vivo (la consola queda con Ctrl+C funcional).
- **`ui/index.html`** (nuevo): HTML plano sin CSS de diseño — un `<div>` de
  estado, un `<pre>` con el feed cronológico, y los 3 controles de entrada.

### Con o sin ventana

`config_voz.json` ganó `"ui": false` (default) + `"ui_width"/"ui_height"`.
Con `ui: false`, el camino de consola **nunca importa pywebview** (verificado
con un test que intercepta `__import__` y falla si `webview` se intenta
cargar) — comportamiento idéntico al cierre de Fase 3.

## 4. E3 — Las 3 entradas cableadas

- **Confirmar/Cancelar** (`PuenteUI.responder_gate`) y **clarificación**
  (`PuenteUI.responder_clarificacion`) llaman a `notificador.responder_entrada`,
  que resuelve el MISMO `Voz.preguntar()` que hoy usa la voz — no hay una
  implementación paralela del gate. `Voz.preguntar()` (en `asistente.py`)
  ahora arranca un hilo para el mic Y registra un receptor para la UI;
  **el primero de los dos que llega gana** (`threading.Event`), el otro se
  descarta sin efecto (verificado en ambos sentidos, ver §6).
- **Orden escrita** (`PuenteUI.enviar_orden`) entra al pipeline por
  `orquestador.atender_voz` — la MISMA función que usa el ciclo de voz tras el
  STT. **Desviación documentada del brief:** el brief sugería extraer la
  entrada de `router/cli.py`; no se hizo porque `cli.py` es el camino de
  teclado HISTÓRICO (Fase 2), sin soporte de delegación en fondo ni cola de
  eventos — usarlo para las órdenes de la UI habría creado DOS caminos
  distintos para `claude_code` (uno con fondo, otro sin). `atender_voz` ya es
  el punto de entrada compartido real desde la Fase 3; reutilizarlo es lo que
  de verdad evita duplicar lógica.
- **Concurrencia:** `notificador.PROCESANDO` (lock) asegura que solo una
  orden (voz O UI) se procese a la vez. Si la UI manda una orden mientras la
  voz está en medio de otra (o viceversa), la segunda se avisa
  ("Estoy procesando otra orden, espera.") y NO se encola — misma política que
  "todavía estoy con la tarea anterior" del fondo (Fase 3 · S3).

## 5. Hallazgo real corregido (no introducido esta sesión): race en `log.py`

Durante la regresión, `voz/test_eventos.py` falló intermitentemente
(**~1 de cada 3–10 corridas**, `JSONDecodeError: Extra data`) al leer
`historial.jsonl`. Causa raíz: con la delegación asíncrona (Fase 3 · S3), el
hilo principal y el hilo de fondo pueden llamar a `log.registrar()` casi
simultáneamente sobre el MISMO archivo; dos `open(ruta, "a")` independientes
escribiendo en paralelo pueden entrelazar bytes en Windows y corromper una
línea JSON. **Fix:** `router/log.py` ganó un `threading.Lock()` de proceso
alrededor de la escritura — sin cambiar el formato ni el contrato. Verificado:
**20/20 corridas limpias** tras el fix (antes: fallaba ~1 de cada 3).

## 6. Validación — números reales

### Suite nueva: `ui/test_ui.py` — **14/14 verde**

1. Los 7 estados del orquestador llegan al hook (`procesando`, `gateado`,
   `clarificacion`, `tarea_en_fondo`, `anuncio` en un escenario; `idle`,
   `capturando`, `procesando` en `ejecutar_bucle` con captura/STT fake).
2. Orden escrita (`PuenteUI.enviar_orden`) recorre el pipeline completo y
   ejecuta de verdad (archivo creado en disco).
3. Gate resuelto por CLIC (`responder_entrada` gana la carrera contra un mic
   simulado sin presión).
4. Gate resuelto por VOZ con clic tardío descartado (`responder_entrada`
   devuelve `False`: nadie escuchaba ya).
5. Clarificación resuelta por texto de la UI (mismo `preguntar()` que la voz).
6. Un suscriptor que LANZA (simula un crash/cierre de ventana) no rompe
   `atender_voz` — la orden se ejecuta igual.
7. Arranque sin ventana: se interceptó `__import__` para comprobar que
   `ejecutar_bucle` (camino de consola) nunca intenta cargar `webview`.

Además: `create_window()` verificado con el HTML y el `PuenteUI` REALES
(no solo mocks), sin arrancar el loop bloqueante — confirma que la ventana se
construye sin excepciones antes de pedirle a Gabriel que la abra de verdad.

### Regresión completa — **8/8 suites verdes, 167 asserts, 0 fallos**

| Suite | Asserts |
|---|---|
| `benchmark/test_riesgo.py` | 12/12 FN atrapados (sin contador de asserts) |
| `benchmark/test_trampa.py` | 13 |
| `benchmark/test_ejecutor.py` | 32 |
| `benchmark/test_delegado.py` | 31 |
| `benchmark/test_sistema.py` | 25 |
| `voz/test_voz.py` | 18 |
| `voz/test_eventos.py` | 34 (verificado 20/20 tras el fix del race) |
| `ui/test_ui.py` (nueva) | 14 |

### Smoke manual guiado — **PENDIENTE, para Gabriel**

Con `python voz\asistente.py --ui` (o `config_voz.json: "ui": true`):

| # | Cómo forzar el estado | Qué debe verse en la ventana |
|---|---|---|
| 1 | Recién arrancado, antes de F8 | Estado = `idle` |
| 2 | Mantén F8 | Estado = `capturando` |
| 3 | Suelta F8 | Estado = `procesando`, feed muestra tu frase |
| 4 | Di algo destructivo ("borra todo") | Estado = `gateado`, feed muestra la pregunta |
| 4a | Responde por VOZ ("confirmo") | Se ejecuta; feed muestra "Listo, hecho." |
| 4b | (repetir 4) Responde con el botón **Confirmar** | Se ejecuta igual — MISMO mecanismo |
| 5 | Orden ambigua ("mueve el archivo") | Estado = `clarificacion`; responde escribiendo en el campo y pulsando "Responder" |
| 6 | Orden `claude_code` (p. ej. "hazme un script...") | Estado = `tarea_en_fondo`; sigue usando F8 para OTRA orden local mientras tanto |
| 7 | Espera a que la tarea de fondo termine | Estado = `anuncio`; el feed muestra el resultado sin que hayas hecho nada |
| 8 | Escribe una orden en el campo "Orden escrita" y pulsa "Enviar orden" | Recorre el pipeline igual que por voz |
| 9 | Cierra la ventana (X) con una tarea en fondo corriendo | La consola dice "la voz SIGUE activa"; Ctrl+C ahí cierra limpio |

Gabriel: al validar, reporta N/N de los 9 pasos + qué tan natural se sintió la
respuesta inmediata de delegación (E1 debería hacer que YA NO haya una espera
larga sorpresiva en la primera orden del día).

## 7. Límite conocido, documentado (no resuelto esta sesión)

Con la ventana abierta, `webview.start()` ocupa el hilo principal con el
message-loop nativo de WebView2. Un Ctrl+C en la consola **mientras la
ventana sigue abierta** no dispara el cierre limpio de `ejecutar_bucle` (corre
en otro hilo y no recibe la señal). Cerrar la ventana primero deja el bucle de
voz corriendo en consola con Ctrl+C funcionando normal ahí — es el camino de
cierre recomendado por ahora. Pulido de cierre en modo ventana: Sesión 2/3.

## 8. Prohibido en esta sesión (respetado)

Sin CSS de diseño/estética/animaciones/ventana sin bordes/always-on-top. Sin
polling en ninguna dirección (todo push vía `evaluate_js`, verificado seguro
cross-thread). No se tocó lógica de decisión, transiciones del orquestador,
clasificador, capa de riesgo, prompt de gemma, ni el esquema JSON. No se
amplió el sandbox ni la lista blanca de apps. Sin wake word, historial
navegable, settings desde UI, estadísticas, tray icon, toasts. Todas las
llamadas a pywebview/Ollama se verificaron contra lo instalado antes de
usarse (research en §1).

## 9. Pendientes para Sesión 2

- Estética real (CSS, layout, quizás frameless/always-on-top si Gabriel lo
  pide).
- Pulir el cierre en modo ventana (Ctrl+C con ventana abierta).
- Validación en vivo del smoke guiado (§6) con Gabriel — **bloqueante para dar
  por cerrada esta sesión del todo**, aunque el código y los tests ya están
  completos y en verde.

## 10. Adenda 19/07/2026 — corrección post-sesión (Claude Cowork)

**Hallazgo.** La validación en vivo de Gabriel (que reportó: `--ui` ignorado,
`python -m ui.app` abría ventana sin voz, y modo debug de pywebview encendido)
se hizo SIN QUERER sobre los restos de la sesión de Codex descartada
(`ui/app.py`, `ui/bridge.py`, `ui/__init__.py` y un `FASE4_SESION1.md`
distinto), que seguían sueltos en el árbol local. Además la copia local estaba
4 commits atrás de `origin/main`: la Sesión 1 real (este documento,
`ui/puente.py`, `ui/ventana.py`) nunca se había bajado. De los 3 síntomas,
2 no existían en la versión real (no hay `ui/app.py`; el debug nunca estuvo
encendido en `ui/ventana.py`).

**Acciones (Claude Cowork, autorizado por Gabriel como escritor):**

1. Árbol local sincronizado a `fe69f4b`; restos de Codex respaldados fuera
   del repo y eliminados.
2. Corrección real aplicada: `voz/asistente.py` ahora acepta `--ui` vía
   argparse (equivale a `"ui": true` en `config_voz.json`; el flag fuerza la
   ventana, sin flag manda la config). `--help` funciona.
3. Regresión: `ui/test_ui.py` PASS completo (estados, orden escrita, gate por
   clic/voz, clarificación, resiliencia, arranque sin ventana).

**Arranque para el smoke:** `python voz\asistente.py --ui` desde la raíz del
repo.
