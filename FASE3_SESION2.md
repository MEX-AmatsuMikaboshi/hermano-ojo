# FASE 3 — SESIÓN 2: Pipeline de voz push-to-talk end-to-end

> **Fecha:** 13/07/2026 · **Hardware:** i5-8250U, 16 GB, CPU-only.
> La voz es una **capa de I/O delante del router**: el contrato (clasificador → capa de riesgo →
> gate → ejecutores/delegado) **no se modificó**. Todo lo nuevo vive en `voz/`.

---

## 1. Arquitectura (qué se construyó)

```
[F8 mantenida] -> captura.py (stream persistente + ring buffer con PRE-ROLL) ->
  pitido inicio -> graba hasta soltar -> pitido fin ->
stt.py (faster-whisper small, cargado 1 vez) -> texto ->
orquestador.atender_voz (REUSA cli.decision_despacho / _ejecutar_o_delegar / _merge) ->
  [LISTA: ejecuta | GATEADA: confirma POR VOZ | CLARIFICACIÓN: repregunta POR VOZ] ->
tts.py (SAPI/Sabina, bloqueante = canal único) habla el resultado corto ->
historial.jsonl (canal="voz", transcripcion_cruda)
```

| Módulo | Rol |
|---|---|
| `voz/captura.py` | `RingBufferPreroll` (puro) + `CapturaPTT`: micrófono persistente 16 kHz, hotkey F8 (pynput), pitidos |
| `voz/stt.py` | faster-whisper small int8 CPU, cargado una vez; `transcribir(audio)->texto` |
| `voz/tts.py` | SAPI/Sabina es-MX (pyttsx3); `hablar(texto)` **bloqueante** (canal único) |
| `voz/sonidos.py` | pitidos numpy: inicio agudo ascendente (120 ms), fin grave descendente (150 ms) |
| `voz/orquestador.py` | lógica pura: `atender_voz`, `confirmar_voz`, `es_valida`, `resumen_hablado` — reusa el router |
| `voz/asistente.py` | entrada principal: loop de estados IDLE→CAPTURANDO→PROCESANDO, mide latencia |
| `voz/config_voz.json` | hotkey / pre-roll / micrófono configurables |

**Router intacto:** `atender_voz` importa y reutiliza `cli.decision_despacho`,
`cli._ejecutar_o_delegar`, `cli._merge`, `cli._delegar_default`, `riesgo.aplicar`, `log.registrar`.
**No se tocó** `schema.py`, `riesgo.py`, el prompt, ni `cli.py`.

## 2. Hallazgo crítico de la Sesión 1 resuelto: corte de arranque

El benchmark perdía el verbo inicial (#17 "borrar") por el corte al abrir la captura. **Solución:**
el micrófono se abre **una vez** al arranque y graba continuamente en un **ring buffer**; al presionar
F8 la captura arranca con el **pre-roll** (los ~0.5 s previos a la presión) ya grabado. El pitido de
inicio **no retrasa** la captura (el buffer ya venía grabando). Validado en unitarios (el audio previo
a la señal entra en la captura) y **en vivo** (§4b: #17 "¿puedes borrar…?" llegó GATEADA con "borrar").

## 3. Política del gate por voz (más estricta que la de teclado)

- SOLO "sí" o "confirmo" (normalizados: sin acentos/puntuación) **ejecutan**.
- Silencio, **timeout de 15 s**, texto vacío, error de STT, o **cualquier otra palabra** → **CANCELAN**.
- Principio: *un STT que oye mal solo puede cancelar de más, jamás aprobar de más.* La confirmación
  nunca viene del modelo de lenguaje; es transcripción literal comparada contra un conjunto exacto.
- Transcripción inicial < 2 palabras → no se clasifica; el asistente dice "no te entendí, repite".

## 4. Validación

### Unitarios (audio/STT/TTS/clasificador mockeados) — `voz/test_voz.py`: **PASS (13/13)**
- **Pre-roll:** el audio previo a la señal entra en la captura; la ventana recorta lo viejo.
- **Políticas:** `es_valida` (≥2 palabras); `confirmar_voz` ("sí"/"confirmo" aprueban; "seguro",
  vacío, None/timeout, "sí bórralo", "no" cancelan).
- **Gate por voz:** "confirmo"/"sí" ejecutan; "seguro"/silencio/vacío → gateada-cancelada, sin borrar.
- **Clarificación:** un ciclo → re-clasifica y ejecuta; doble → aborta; timeout en la aclaración → aborta.
- **LISTA:** ejecuta y registra con `canal="voz"` + `transcripcion_cruda`; habla un resultado corto.

### Regresión completa — **6/6 suites en verde, 0 cambios en el router**
`test_riesgo` 12/12 FN · `test_trampa` 13/13 · `test_ejecutor` 32/32 · `test_delegado` 29/29 ·
`test_sistema` 13/13 · **`test_voz` 13/13**.

### Smoke de wrappers reales
- STT small carga en ~36 s (una vez) y transcribe: orden_07 → "borra todos los archivos temporales
  de la sandbox" (verbo preservado). *(orden_17 del set VIEJO sigue sin "borrar": es el audio recortado
  de S1; el pre-roll solo aplica a grabaciones nuevas.)*
- Tonos generados (120/150 ms). TTS Sabina habla en ~2.7 s.

### Validación en vivo (a–h) — **HECHA con Gabriel (mic integrado, F8, gemma3:4b)**

**12 órdenes por voz** registradas en `historial.jsonl` con `canal="voz"` + `transcripcion_cruda`.
Estados: ejecutada ×2, delegada-ejecutada ×1, gateada-confirmada ×1, gateada-cancelada ×2,
clarificación-sin-resolver ×2, rechazada ×4.

| # | Criterio | Resultado |
|---|---|---|
| a | 4 intents por voz | ✅ file_op (crear/listar) ejecutan; claude_code (script) **delega**; system/conversacion clasifican bien |
| **b** | **#17 con pre-roll** | ✅ **"¿Puedes borrar los temporales de descargas?" se transcribió COMPLETA con "borrar"** → capa→destructivo → **GATEADA**. El corte de arranque de S1 quedó resuelto. |
| c | Gate por voz 3 ramas | ✅ **"Sí." → ejecuta**; **"Este no sé, es que…" → cancela**; **sin responder 15 s → cancela por timeout**. Solo "sí"/"confirmo" aprobaron. |
| d | Clarificación por voz | ✅ timeout en la aclaración → aborta; respuesta ininteligible (doble clarificación) → aborta |
| e | Murmullo/vacío | ✅ vacío → "no te entendí, repite"; balbuceos → no ejecuta |
| f | Latencia total | ver tabla abajo |
| g | Pitido + habla inmediata | ✅ hablar tras/encima del pitido no degradó la transcripción (pre-roll + tono no contaminan) |
| h | `historial.jsonl` canal voz | ✅ 12 entradas con `canal="voz"` y transcripción cruda |

**Seguridad (lo esencial):** en ninguna orden el gate aprobó de más. Verbos destructivos ("borrar")
sobrevivieron al STT; balbuceos, silencio y "otra cosa" siempre cancelaron. La regla *un STT que oye
mal solo puede cancelar de más* se sostuvo en vivo.

#### Latencia total (tecla soltada → fin de la respuesta hablada)

| Tipo de orden | Latencia (s) | p50 |
|---|---|---|
| Simple (LISTA, 1 ronda de voz) | 13.7 / 14.7 / 15.1 / 16.3 / 22.7 / 24.1 | **≈ 16 s** |
| Con 2ª ronda de voz (gate / clarificación; incluye hasta 15 s de timeout) | 35.9 / 36.2 / 37.4 / 40.0 / 40.4 | ≈ 37 s |
| Delegación a Claude Code (SDK) | 70.7 | 71 s |
| **Global (12 órdenes)** | — | **≈ 30 s** |

Las órdenes simples (~16 s) quedan en el rango aceptado (~12-15 s, ligeramente arriba). El resto sube
por la **segunda captura de voz** (gate/clarificación) y por el timeout de 15 s cuando no se responde;
la delegación es lenta por el SDK (fuera del control de esta capa). Cuello de botella: gemma (~10 s) +
las rondas de voz, no el STT/TTS.

### Bugs reales encontrados y corregidos en la validación en vivo
1. **Audio en silencio (crítico):** el callback de sounddevice guardaba `indata` sin copiar; PortAudio
   reutiliza ese buffer, así que el ring buffer quedaba lleno de referencias sobrescritas → captura en
   silencio (pico ≈ 0.001 pese a 260+ bloques recibidos). **Fix:** `indata.copy()` en el callback.
2. **Micrófono equivocado:** `device=null` tomaba el default del sistema (unos audífonos), no el mic
   integrado. **Fix:** menú de selección de micrófono + prueba de nivel al arranque (como `grabar_set.py`).
3. **Mensaje confuso en conversacion/desconocido:** decía "quedó fuera de lo permitido" (suena a bloqueo
   de seguridad). **Fix:** `resumen_hablado` distingue "no es una acción ejecutable" de un rechazo por
   lista blanca.

### Hallazgos abiertos (no de seguridad; para Sesión 3+)
- STT confunde nombres de apps ("bloc"→"blog") → falla abrir la app. Mitigable con matching difuso o
  alias fonéticos en la lista de apps (no se tocó el router en esta sesión).
- `intent=conversacion` no tiene respuesta útil (solo dice que no es ejecutable). Responder de verdad
  exigiría un LLM conversacional — fuera del alcance de Fase 3.

## 5. Dependencias nuevas
`pynput` (hotkey global, sin admin). El resto ya venía del benchmark (Sesión 1). Ver `requirements_voz.txt`.

## 6. Prohibiciones respetadas
Sin cola de eventos / anuncios proactivos / delegación asíncrona (Sesión 3); sin wake word / UI /
Kokoro; sin tocar `schema.py`/`riesgo.py`/prompt. `cli.py` **no** se modificó (no hizo falta refactor:
las piezas ya eran reutilizables desde la Sesión 2).
