# FASE 3 — SESIÓN 3: Cola de eventos + delegación asíncrona + anuncios proactivos + matching difuso

> **Fecha:** 13/07/2026 · **Hardware:** i5-8250U, 16 GB, CPU-only.
> Cierra la Fase 3. El router (clasificador → capa de riesgo → gate → ejecutores/delegado)
> sigue INTACTO en su contrato; lo nuevo es cómo la capa de voz espera, anuncia y delega.

---

## 1. Decisiones aplicadas (del brief, no reabiertas)

- Anuncios proactivos **SOLO en IDLE**; si hay orden en curso, el evento **espera en cola**.
  Nunca se interrumpe a Gabriel.
- **Canal de audio único**: los anuncios usan el mismo `hablar()` bloqueante.
- La **denegación del perímetro NO cambia**: fuera del sandbox se deniega igual. Lo nuevo
  es que ahora **SE ANUNCIA**. Nada de aprobar ampliaciones por voz (diferido a Fase 5).
- El **matching difuso solo mapea HACIA la lista blanca** de apps; jamás abre una fuera de ella.
- **Cierre limpio decidido** (lo más simple): con tarea en fondo, el asistente **avisa y ESPERA**
  (`join`); la espera es finita porque `delegar()` ya acota con timeout (180 s). No se cancela.

## 2. Qué se construyó

```
                       ┌────────────── hilo de fondo ───────────────┐
claude_code post-gate ─┤ delegado.delegar (SDK, política intacta)   │
  respuesta inmediata  │   └─ al_denegar ──► eventos.publicar(...)  │
  "va, se lo encargué" │ al terminar ─────► eventos.publicar(...)   │
                       └────────────────────────────────────────────┘
loop IDLE: anunciar_pendientes() drena la cola → habla cada anuncio
           → historial.jsonl (estado='anuncio', canal='proactivo')
```

| Pieza | Qué hace |
|---|---|
| `voz/eventos.py` (nuevo) | Cola thread-safe (`queue.Queue`). Evento = `{tipo, mensaje_hablable, timestamp, datos}`. Tipos: `tarea_terminada`, `tarea_fallida`, `acceso_denegado_delegado` (conjunto abierto: recordatorios en Fase 5). `publicar()` llamable desde cualquier hilo; `drenar()` solo la llama el loop en IDLE. |
| `voz/fondo.py` (nuevo) | `DelegadorFondo`: **UNA** delegación en hilo a la vez. Al terminar registra el estado real en historial (`en_fondo: true`) y publica terminada/fallida con resumen de 1 frase. Excepción del delegar → `tarea_fallida` (el hilo no muere mudo). |
| `router/delegado.py` | Hook opcional `al_denegar(tool, motivo)` en `politica_permisos`/`construir_opciones`/`delegar`: se invoca DESPUÉS de decidir la denegación, solo observabilidad; un error suyo no altera la política (probado). |
| `voz/orquestador.py` | `_delegar_en_fondo`: post-gate (LISTA o GATEADA confirmada), lanza y responde ya. Con una en curso → habla "todavía estoy con la anterior", registra `delegada-rechazada-ocupado`, **no encola**. `anunciar_pendientes()`: drena + habla + registra canal `proactivo`. Sin `fondo` inyectado, el camino síncrono de S2 sigue igual (compat). |
| `voz/asistente.py` | El loop espera la hotkey con timeout de 0.5 s para volver a IDLE y drenar anuncios (un resultado de fondo se anuncia en segundos, nunca a media orden). Cierre: avisa, espera el fondo, anuncia el desenlace y sale. |
| `router/config.py` | `ALIAS_FONETICOS` (errores comunes de STT → alias YA permitido: "blog de notas"→bloc de notas, etc.) + matching difuso `difflib` con `UMBRAL_DIFUSO = 0.85` (conservador). Candidatos = solo alias de la lista blanca. Sin coincidencia clara → mismo rechazo de siempre. |

Estados nuevos de historial: `delegada-en-fondo`, `delegada-rechazada-ocupado`, `anuncio`
(documentados en `log.py`). Las órdenes **locales** (file_op/system) sí corren mientras el
delegado trabaja en fondo; solo la delegación está acotada a una.

## 3. Umbral difuso: por qué 0.85

`difflib.SequenceMatcher.ratio`: `notepat→notepad` 0.857 y `calculadors→calculadora` 0.909
**pasan**; `wordpad` vs notepad 0.571, `notion` 0.462, `notas` a secas ≤0.625 y
`explorador web` 0.833 **se rechazan**. En la duda, rechaza — jamás adivina hacia una app
no listada (los candidatos SON la lista blanca, así que ni un umbral mal puesto podría
abrir una app fuera de ella).

## 4. Validación

### Unitarios y regresión — **7/7 suites en verde, 0 regresiones**

| Suite | Resultado |
|---|---|
| `benchmark/test_riesgo.py` | 12/12 FN atrapados (intacta) |
| `benchmark/test_trampa.py` | 13 checks PASS (intacta) |
| `benchmark/test_ejecutor.py` | 32 checks PASS (intacta) |
| `benchmark/test_delegado.py` | **31** checks PASS (29 + 2 nuevos de `al_denegar`: avisa solo al denegar; observador roto no rompe la denegación) |
| `benchmark/test_sistema.py` | **25** checks PASS (13 + 12 nuevos de matching difuso: fonéticos y difflib aciertan; wordpad/notion/notas/spotify/excel/"explorador web" rechazadas) |
| `voz/test_voz.py` | 18 checks PASS (intacta: el camino síncrono de S2 no cambió) |
| `voz/test_eventos.py` (nueva) | **27** checks PASS |

Lo que cubre `test_eventos` (mocks, sin mic/TTS/SDK):
- Cola: FIFO, drenado vacía, publicación desde 8 hilos (40/40).
- **El anuncio espera**: publicado durante una orden NO se habla; solo `anunciar_pendientes`
  en IDLE lo habla y registra (`estado='anuncio'`, `canal='proactivo'`).
- Delegación async: respuesta inmediata (`delegada-en-fondo`), al terminar publica
  `tarea_terminada`/`tarea_fallida` y registra el estado real con `en_fondo`.
- Segunda delegación con una en curso → `delegada-rechazada-ocupado` hablando, sin encolar;
  una orden **local** sí ejecuta mientras el fondo trabaja.
- Denegación del delegado → `acceso_denegado_delegado` publicado ANTES del desenlace (FIFO),
  con herramienta y motivo.
- Gate por voz + fondo: "confirmo" → delega en fondo; "no"/timeout → cancela sin lanzar.

### Validación de cierre en vivo (a–e) — **PENDIENTE de correr con Gabriel**

Checklist exacta (asistente vivo, mic + F8 + gemma3:4b):

- [ ] **a.** Orden delegada por voz → respuesta inmediata → OTRA orden local mientras el fondo
      trabaja → al volver a IDLE, anuncio hablado del resultado real.
- [ ] **b.** Tarea delegada que intente salir del sandbox → anuncio de qué intentó y cómo
      quedó la tarea.
- [ ] **c.** "Abre el blog de notas" (o como lo oiga el STT) → notepad abre.
- [ ] **d.** Cierre con tarea en fondo → avisa, espera, anuncia y cierra limpio.
- [ ] **e.** Reportar N/N total + latencia percibida de la respuesta inmediata de delegación
      (esperada ≈ la de una orden simple, ~16 s: gemma ~10 s + TTS; el SDK ya no bloquea).

> Esta sección se completará con los números reales de la corrida en vivo antes del tag
> `fase3-cierre`.

## 5. Prohibiciones respetadas

Sin wake word / UI / Kokoro / conversación LLM / permisos por voz. **No se tocó**
`schema.py`, `riesgo.py` ni el prompt del clasificador. Listas blancas NO ampliadas:
los alias fonéticos y el difuso solo mapean hacia las apps YA permitidas. `cli.py`
(teclado) intacto: la delegación asíncrona es de la capa de voz.
