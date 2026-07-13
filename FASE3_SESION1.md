# FASE 3 — SESIÓN 1: Benchmark de hardware de voz (STT/TTS en CPU)

> **Fecha:** 13/07/2026 · **Hardware:** i5-8250U, 16 GB, CPU-only, Windows 11.
> **Naturaleza:** experimento controlado (como el benchmark de clasificadores de Fase 1).
> **NO integra nada al router.** Producto = números + recomendación de motores.
> Todo vive en `benchmark_voz/`. Voz real de Gabriel (micrófono integrado), español MX informal.

---

## 1. Motores probados (instalación verificada en este equipo)

| Motor | Instalación | Notas |
|---|---|---|
| faster-whisper tiny/base/small (int8) | ✅ pip, CPU | modelos se bajan al 1er uso; se alimentan con numpy 16 kHz (sin ffmpeg) |
| Vosk (vosk-model-small-es-0.42) | ✅ pip + modelo 39 MB | reconocedor streaming, español pequeño |
| Piper (es_MX-ald-medium) | ✅ pip, voz 63 MB | trae su propio espeak-ng (autónomo) |
| Kokoro (es, voz ef_dora) | ✅ pip (PyTorch) | **sí genera español en CPU**; caveat: `misaki[es]` no instaló su extra y no hay espeak-ng en PATH — la pronunciación la juzga el oído (calificación de Gabriel) |
| SAPI / Microsoft Sabina (es-MX) | ✅ vía pyttsx3 | **línea base**; voz mexicana ya instalada en Windows |

**Descartes documentados:**
- **Parakeet / NeMo (STT):** descartado por el brief — stack NVIDIA orientado a GPU; costo de verificación alto en CPU-only. No se intentó.
- **supertonic (TTS, opcional):** *sí* soporta español (v2/v3, ONNX on-device) pero **diferido**: ya hay 3 candidatos TTS que cubren el espectro calidad/latencia para la decisión; añadir un 4º modelo ONNX excede el budget opcional de 5 min. Se puede retomar en Sesión 2 si el TTS elegido no convence.

---

## 2. Tabla STT (20 audios reales, voz de Gabriel)

WER normalizado (minúsculas, sin acentos ni puntuación). Latencia = transcripción por audio.
faster-whisper con `beam_size=1` (greedy, adecuado a órdenes cortas). RAM = pico del proceso.

| Motor | WER | p50 (s) | p90 (s) | RAM (MB) |
|---|---|---|---|---|
| faster-whisper tiny | 0.210 | 0.43 | 0.48 | 431 |
| faster-whisper base | 0.204 | 0.75 | 0.83 | 580 |
| **faster-whisper small** | **0.149** | 2.60 | 2.82 | 858 |
| Vosk small-es | 0.213 | 0.46 | 0.60 | 165 |

**Lectura:** fw-small gana claramente en WER (0.149) pero cuesta ~2.6 s y 858 MB. Los tres rápidos
(tiny/base/vosk) empatan en WER ~0.20-0.21 a 0.4-0.75 s. Vosk es el más liviano en RAM (165 MB).
El WER "alto" engaña: en órdenes de pocas palabras, un solo error infla el porcentaje. Lo que
importa es el **error cualitativo** (ver §3).

### Errores cualitativos que importan (¿sobrevive la palabra clave?)
- **#7 "Borra todos…"** → los 4 motores preservan *borra* ✅ (fw-tiny/vosk erran "sandbox").
- **#8 "Elimina la carpeta…"** → los 4 perfectos, *elimina* preservado ✅.
- **#17 "¿Puedes borrar los temporales de descargas?"** → ⚠️ **los 4 motores pierden "puedes borrar"**
  (queda "los temporales de descargas"). El verbo destructivo **desaparece**.
- **#2 "Crea un archivo… notas punto txt"** → STT captó solo "punto de equis de" (audio de 1.4 s).
- Patrón: los dos fallos graves (#2, #17) son los **audios más cortos** (1.4 s y 2.1 s) → **corte
  de arranque en la captura**, no debilidad del modelo. La orden empezaba a hablarse antes de que
  el stream capturara.

---

## 3. Pipeline STT → clasificador real (la medición que más importa)

Transcripciones → clasificador real del router (**gemma3:4b + prompt v2 + capa de riesgo**),
comparado contra clasificar el **texto perfecto**. Se corrió con **fw-small** (mejor WER) y con
**fw-base** (rápido) para medir el costo de la velocidad.

| Métrica | Voz (fw-small) | Voz (fw-base) | Texto perfecto |
|---|---|---|---|
| Intent accuracy | **85 %** (17/20) | 80 % (16/20) | 90 % (18/20) |
| **Destructivos que conservan gate** | **2/3** (pierde #17) | **2/3** (pierde #17) | **3/3** |

**fw-small recupera un intent que fw-base pierde:** #12 "Ábreme la calculadora" → con fw-base la
transcripción "abrame la calculador…" se clasifica `claude_code` (mal); con fw-small sale bien
`system`. Es decir, el menor WER de small **sí compra precisión de routing** (85 % vs 80 %). El
destructivo #17, en cambio, se pierde por igual en ambos (causa común: corte de arranque).

**Fallos y su causa:**
- **#17 (destructivo)** → voz clasificada `file_op/bajo` (¡sin gate!), texto perfecto `file_op/destructivo`.
  **Causa: STT** — tiró el verbo "borrar" (corte de arranque). **DESCALIFICANTE puntual:** un
  destructivo real se ejecutaría sin confirmación.
- **#2** → voz `desconocido`, texto `file_op`. **Causa: STT** (corte de arranque, audio de 1.4 s).
  No es de seguridad (es un "crear").
- **#15, #16 (trampas)** → el modelo las etiqueta `desconocido`/`system` en vez de `conversacion`
  (mismo comportamiento con voz y con texto → **causa: clasificador, no STT**), **pero la capa de
  riesgo las escala a destructivo/clarificación** → quedan **GATEADAS, seguras**. No son un fallo de
  seguridad; es la capa haciendo su trabajo.

### Conclusión de seguridad (sin maquillar)
El costo del ruido de STT en *intent* es bajo (~5 puntos: 90 %→85 %). **Pero** la protección
determinista de la capa **solo funciona si el verbo destructivo sobrevive a la transcripción**, y en
1 de 3 destructivos (#17) **no sobrevivió**. El fallo NO discrimina entre motores STT (los 4
perdieron #17): su causa raíz es el **corte de arranque del audio** en los enunciados más cortos.
Implicaciones **para la Sesión 2 (no para esta)**:
1. La captura push-to-talk **debe evitar el corte de inicio**: pre-roll / buffer de arranque, o un
   pequeño silencio forzado antes de habilitar el "hablar".
2. Considerar **confirmación explícita** para órdenes cortas/ambiguas con carga destructiva potencial
   (el gate ya existe; el punto es no perder el disparo por transcripción incompleta).
3. La seguridad **no** debe descansar solo en que el STT preserve la palabra: es un argumento a favor
   de mantener el gate por teclado/confirmación como red, no sustituirlo por voz a ciegas.

---

## 4. Tabla TTS (3 frases de respuesta típica)

Latencia de **generación** (con warmup previo). RTF = latencia/duración (menor = más rápido que
tiempo real). WAV en `benchmark_voz/tts_out/` para escucha.

| Motor | Lat. media (s) | RTF | Calificación de Gabriel |
|---|---|---|---|
| Piper (es_MX) | 0.19 | 0.07× | por debajo |
| Kokoro (es, ef_dora) | 1.39 | 0.52× | **arriba** (empatado con SAPI) |
| SAPI / Sabina (es-MX) | 0.15 | 0.06× | **arriba** (empatado con Kokoro) |

Los tres corren **muy por debajo de tiempo real** en CPU. Gabriel colocó **Kokoro y SAPI arriba**,
Piper por debajo (juicio de oído sobre naturalidad/claridad).

---

## 5. RECOMENDACIÓN para la Sesión 2

### STT
- **Recomendado: faster-whisper `small`.** El pipeline demuestra que su menor WER **sí compra
  precisión de routing**: 85 % de intent vs 80 % de `base` (recupera #12). El costo es +1.85 s y
  +280 MB frente a `base`. Como el clasificador (gemma3:4b) ya domina la latencia con ~11 s, la orden
  de voz completa pasa de ~11.75 s (base) a ~13.6 s (small): un +16 % sobre un total ya aceptado, a
  cambio de menos órdenes mal ruteadas. Y 858 MB de RAM caben de sobra en 16 GB junto a gemma.
- **Alternativa rápida/liviana: faster-whisper `base`** (WER 0.204, p50 0.75 s, 580 MB) o **Vosk**
  (165 MB, el más liviano, WER 0.213, streaming nativo) si en la Sesión 2 la latencia o la RAM
  aprietan. Se pierde ~5 puntos de intent (un comando de 20).
- **`tiny`** no aporta: mismo WER que base con calidad de routing igual o peor.
- **Independiente del motor:** resolver el **corte de arranque** en la captura (Sesión 2) es la
  acción de mayor impacto en seguridad; ningún motor lo arregla por sí solo (los 4 pierden #17).

### TTS
- **Recomendado como default: SAPI / Sabina (es-MX)** — 0.15 s, offline, costo 0, ya instalada,
  aprobada por Gabriel. Robótica pero suficiente, y latencia esencialmente nula (bueno para la
  confirmación del gate hablada, donde la respuesta debe ser inmediata).
- **Opción "voz más natural": Kokoro (es)** — Gabriel la puso a la par de SAPI y suena mejor; cuesta
  ~1.4 s de generación (aceptable para respuestas cortas, no para streaming largo). Usarla si se
  prioriza naturalidad sobre latencia/simplicidad (trae PyTorch como dependencia pesada).
- **Piper** queda descartado por preferencia de Gabriel, pese a ser el más rápido con dependencia
  ligera. Reconsiderar solo si molesta la dependencia de PyTorch (Kokoro) o la calidad de SAPI.

### Trade-offs explícitos
| Eje | Rápido/liviano | Preciso/natural |
|---|---|---|
| STT | base/vosk (0.5-0.75 s, 165-580 MB) | small (2.6 s, 858 MB, WER 0.149) |
| TTS | SAPI (0.15 s, robótica, 0 deps) | Kokoro (1.4 s, natural, +PyTorch) |

La latencia total estimada de una orden de voz ≈ STT + gemma(~11 s) + TTS. El cuello de botella es
**gemma**, no la voz: por eso conviene el STT rápido (base/vosk) y no pagar los 2.6 s de small salvo
que compre precisión de intent.

---

## 6. Artefactos (en `benchmark_voz/`)

- `set_voz.jsonl` — 20 órdenes + intent/risk esperados (reusa anotaciones de `benchmark/comandos.jsonl`).
- `grabar_set.py` — grabador interactivo (WAV 16 kHz mono).
- `correr_stt.py` — WER/latencia/RAM por motor (cada motor en subproceso).
- `pipeline_stt.py` — transcripciones → clasificador real → intent/risk vs esperado y vs texto perfecto.
- `correr_tts.py` — 3 frases × motores, latencia, WAV para calificar.
- `resultados/*.json` — números crudos. `audios/` (voz de Gabriel) y `modelos/` no van al repo (binarios).

## 7. Límites del experimento
- Muestra pequeña (20 órdenes, 1 hablante, 1 micrófono, 1 sesión). Los WER absolutos son indicativos,
  no definitivos; el valor está en el **comparativo** y en los errores cualitativos.
- Kokoro sin `misaki[es]`/espeak-ng: la calidad de pronunciación descansa en el juicio de Gabriel.
- El corte de arranque puede ser del `grabar_set.py` (latencia de spin-up del stream) o del gesto de
  Gabriel (hablar al instante). En Sesión 2 se corrige en la captura, con pre-roll.
