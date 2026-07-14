# Contexto rápido — Fase 4 · Sesión 1

> **SUPERADO: la sesión se completó.** Ver `FASE4_SESION1.md` (reporte
> completo con números reales) — este archivo queda solo como snapshot del
> research inicial (arranque de la sesión), no como estado actual.

---
### (histórico, snapshot de arranque de la sesión — ya no vigente como estado)

## Qué se está construyendo

Fase 4 = ventana de escritorio (pywebview) para Hermano Ojo. Esta sesión (1 de 3)
es **puente Python↔JS + esqueleto funcional, sin estética** (la UI debe verse
fea a propósito; el diseño llega en la Sesión 2).

## Decisiones no reabribles (resumen; ver el prompt completo de la sesión para el detalle)

1. La UI es un OBSERVADOR del orquestador (única fuente de verdad); cero lógica
   de decisión en la UI.
2. Puente por EVENTOS PUSH (Python→JS). Prohibido polling.
3. UI→Python: solo 3 entradas — Confirmar/Cancelar del gate, texto de
   clarificación, orden escrita.
4. El gate por clic usa el MISMO punto de código que el "confirmo" hablado;
   primera respuesta gana, la otra se descarta.
5. Si la UI crashea, la voz sigue funcionando intacta.
6. No tocar: capa de riesgo, contrato clasificador→capa→gate→ejecutores,
   `schema.py`, prompt de gemma. `confidence` no decide nada.
7. Los 7 estados del orquestador son fijos (idle/capturando/procesando/
   gateado/clarificación/tarea en fondo/anuncio) — no agregar "error".
8. No proponer cambio de modelo/prompt por latencia (E1 es keep_alive, no
   cambiar el motor).

## Verificado en este equipo (research hecho, antes de escribir código)

- **pywebview 6.2.1** instalado (no estaba; se agregó a `requirements_voz.txt`).
- **WebView2 Runtime** de Microsoft Edge presente (`150.0.4078.65`) → pywebview
  usará el backend `edgechromium` en Windows (el más estable de los que soporta).
- Firmas reales confirmadas (NO asumidas de memoria):
  - `webview.create_window(title, url=None, html=None, js_api=None, width=800,
    height=600, ..., frameless=False, on_top=False, ...)`
  - `webview.start(func=None, args=None, ..., gui=None, debug=False, ...)`
    — bloqueante, corre en el hilo principal; `func` es el hook para arrancar
    trabajo (ideal para lanzar el loop de voz en un hilo aparte al arrancar).
  - `Window.expose(*functions)` — expone funciones Python a JS; en JS se llaman
    como `window.pywebview.api.nombre_funcion(args)` (devuelve una Promise).
  - `Window.evaluate_js(script, callback=None)` — ejecuta JS desde Python;
    es el candidato para el PUSH de eventos hacia la UI.
- **Pendiente de confirmar antes de implementar el push:** si `evaluate_js` es
  seguro de llamar desde los hilos de fondo de la voz (no desde el hilo
  principal de la GUI) en el backend `edgechromium`. Es el patrón documentado
  de pywebview (llamarlo desde cualquier hilo), pero toca verificarlo con una
  prueba mínima en vivo antes de construir el puente encima, en vez de asumirlo.

## Siguientes pasos (retomar aquí)

1. Leer el código real de `voz\orquestador.py`, `voz\eventos.py`,
   `router\cli.py` y el punto exacto del gate por voz (dónde vive hoy la
   espera de "confirmo"/"sí") — para saber dónde engancha la UI sin duplicar
   lógica ni tocar transiciones.
2. Verificar el mecanismo real de `keep_alive` en la versión de Ollama
   instalada (E1: mantener gemma3:4b caliente entre órdenes).
3. Diseñar el hook de suscripción del orquestador (agregar, no modificar,
   transiciones existentes) + módulo `ui\` con la ventana mínima (zona de
   estado, feed cronológico plano, las 3 entradas).
4. Extraer a función compartida la entrada de `cli.py` que hoy solo usa el
   teclado, si hace falta, para que el input de texto de la UI entre por el
   mismo punto (sin duplicar el pipeline).
5. Cablear Confirmar/Cancelar y clarificación al mismo punto de código que
   hoy resuelve la voz (primera respuesta gana).
6. Tests nuevos (suite de UI) + regresión completa de las 7 suites de Fase 3
   + tests del fix de TTS.
7. Medir latencias de E1 (antes/después del keep_alive).
8. Documentar en `FASE4_SESION1.md` (el reporte completo, no este archivo) y
   comitear en pasos atómicos. Sin tag (el tag es al cierre de Fase 4).

## Prohibido en esta sesión

CSS de diseño/estética, polling en cualquier dirección, tocar clasificador/
capa de riesgo/prompt/schema, estados nuevos, ampliar sandbox o lista blanca
de apps, wake word, historial navegable, settings desde UI, inventar APIs sin
verificar contra lo instalado.
