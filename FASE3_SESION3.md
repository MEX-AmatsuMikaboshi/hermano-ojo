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
- **Cierre limpio decidido** (lo más simple, ajustado con lo visto en vivo): con tarea en
  fondo, el asistente **avisa, espera el desenlace del hilo y lo anuncia** antes de cerrar.
  En la práctica el Ctrl+C de la consola alcanza también al proceso delegado (Windows), así
  que la tarea se interrumpe → es una **cancelación limpia y avisada**; si el hijo sobrevive,
  el join queda acotado por el timeout de `delegar` (180 s).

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
| `voz/test_eventos.py` (nueva) | **31** checks PASS (27 + 4 de los bugs del cierre encontrados en vivo) |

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

### Validación de cierre en vivo (a–e) — **HECHA con Gabriel (13/07/2026, 2 corridas)**

**20 entradas** en `historial.jsonl` (7 órdenes por voz + **8 anuncios proactivos** hablados:
3 tarea_terminada, 4 acceso_denegado_delegado, 1 tarea_fallida).

| # | Criterio | Resultado |
|---|---|---|
| a | Delegación → respuesta inmediata → orden local en paralelo → anuncio del resultado real | ✅ "…liste los archivos" respondió al instante y creó `list_files.py` (anunciado en IDLE). La orden 4 se procesó COMPLETA (clasificó + delegó) mientras la tarea 3 trabajaba en fondo; `prueba.txt` se creó local sin esperar a nadie. Los anuncios SIEMPRE esperaron a IDLE (los de la tarea 3 salieron después de la respuesta de la orden 4, nunca encima). |
| b | Denegación del delegado anunciada | ✅ **4 denegaciones anunciadas** con herramienta y desenlace: `Read` (tarea "cuente palabras"), `AskUserQuestion`/`Write`/`PowerShell` (tarea "archivo de configuración de Windows"). La política denegó igual que siempre; las tareas siguieron y terminaron dentro del sandbox ("no hay intérprete de PowerShell… el script quedó guardado"). |
| c | "Abre el blog de notas" | ✅ El STT oyó **"Abre el blog de notos"** (doble error) y aun así: historial `App abierta: blog de notos (notepad.exe)` — el difuso mapeó hacia la lista blanca. |
| d | Cierre con tarea en fondo | ⚠️→✅ **2 bugs reales encontrados y corregidos** (abajo). Corrida 2: avisó, anunció el desenlace y cerró limpio. Semántica real documentada: el Ctrl+C de la consola alcanza también al proceso delegado (Windows) → la tarea se interrumpe; el cierre es **cancelación limpia y avisada**, no "terminar la tarea" (el brief permitía elegir; quedó documentado). |
| e | Latencia respuesta inmediata de delegación | ✅ Mismo camino que una orden simple (STT+gemma+frase TTS fija): locales 14.3/14.4 s (como S2). Delegaciones: 86.8 s la 1ª (carga fría de gemma, conocida desde F2), 56.7/38.9 s con el fondo consumiendo CPU (contención esperable en laptop CPU-only), 29.4 s en corrida 2. **Contra los 71 s BLOQUEADOS de S2, el loop queda libre al instante y el resultado llega como anuncio.** |

La "segunda delegación con una en curso" no llegó a darse en vivo (la 1ª terminó durante la
clasificación de la siguiente, ~39 s de gemma); queda cubierta por unitario (27→31 checks).

### Bugs reales encontrados en vivo y corregidos
1. **TTS crasheaba en el cierre** (`RuntimeError: run loop already started`): un Ctrl+C a media
   frase interrumpía `runAndWait()` y dejaba el motor pyttsx3 "en loop"; el aviso de cierre
   moría y la tarea de fondo quedaba sin anunciar. **Fix en `tts.py`:** `endLoop()` antes de
   propagar el Ctrl+C + reset-y-reintento si el motor llega pegado. Con unitarios (motor falso).
2. **El Ctrl+C mata al delegado hijo** (exit `3221225786` = STATUS_CONTROL_C_EXIT: Windows manda
   la señal a toda la consola). No es evitable sin controlar cómo el SDK crea el proceso; se
   aceptó y documentó como semántica del cierre (cancelar limpio + avisar), y el anuncio de
   fallo ahora dice "Se interrumpió por el cierre del asistente" en vez de "(sin resumen)".

**Re-verificación en vivo del fix (3ª corrida):** el Ctrl+C cayó DURANTE la frase de respuesta
(el peor caso — no llegó a imprimirse `[latencia total]`): sin traceback, aviso nuevo, anuncio
del desenlace ("falló. Exception: Control request timeout: initialize" — el hijo murió en su
arranque por el Ctrl+C) y cierre limpio. El criterio (d) queda ✅ con el motor TTS real.

## Adenda (13/07/2026, post-cierre): la voz nunca se oyó — causa raíz y arreglo

**Síntoma:** Gabriel no oía NINGUNA salida de voz; toda la validación en vivo se confirmó
por consola. **Diagnóstico aislado:** Sabina instalada ✓, síntesis a WAV ✓ (2.53 s),
volumen del motor 1.0 ✓ — pero en la prueba de oído A/B solo se oyó el pitido
(sounddevice→default), no la voz que "salió" por el mismo default.

**Causa raíz (verificada con `SpVoice.AudioOutput`):** SAPI tiene su PROPIA salida de
audio, independiente del default de Windows. En esta laptop apuntaba a
`Speakers / Headphones (Realtek Audio)` — que Gabriel mantiene con el volumen en 0 —
mientras el default del sistema (y los pitidos) era el headset bluetooth JBL. La voz
sonó siempre en un dispositivo muteado: fallo 100 % silencioso, indetectable por
excepciones. (El fix de `endLoop` de esta sesión NO fue la causa: el diff S2→S3 no
cambia el enrutamiento y el bug existía ya con el `tts.py` de la S2.)

**Arreglo (`voz/tts.py`):** `hablar()` ya no reproduce con SAPI: sintetiza a WAV
(`save_to_file`), **verifica que el audio existe y dura > 0** (levanta `SintesisVacia`
si no — el TTS ya no puede fallar en silencio) y reproduce con sounddevice por
`device_salida` (config_voz.json; `null` = default del sistema, el MISMO canal que los
pitidos). Sigue bloqueante (canal único) y conserva la resiliencia al Ctrl+C.
**Tests:** 5 checks nuevos en `test_eventos.py` (reproduce por el device configurado;
motor pegado reintenta y suena; Ctrl+C no reproduce a medias; síntesis sin WAV o con
WAV vacío → `SintesisVacia`). 7/7 suites verdes.
**Validación de oído (Gabriel):** smoke por la ruta nueva audible ✓ y orden completa en
`asistente.py` con respuesta hablada y anuncio de fondo audibles ✓.

## 5. Prohibiciones respetadas

Sin wake word / UI / Kokoro / conversación LLM / permisos por voz. **No se tocó**
`schema.py`, `riesgo.py` ni el prompt del clasificador. Listas blancas NO ampliadas:
los alias fonéticos y el difuso solo mapean hacia las apps YA permitidas. `cli.py`
(teclado) intacto: la delegación asíncrona es de la capa de voz.
