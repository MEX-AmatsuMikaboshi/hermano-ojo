# Hermano Ojo

Copiloto de voz para Windows que escucha órdenes en español informal y las enruta hacia
Claude Code. Se construye en 5 fases. Este README es el mapa maestro del proyecto: el
recorrido hecho, el estado actual y lo pendiente. El detalle de cada fase está en su
propio documento (ver §Documentos).

> **Última actualización:** 13/07/2026 (**FASE 2 CERRADA** · Sesión 3: ejecutor `system` acotado + validación integral).
> **Hardware objetivo:** laptop i5-8250U, 16 GB, **CPU-only** — la restricción que domina todas las decisiones.

---

## Qué hace (Fase 1–2)

El núcleo es un **clasificador local**: dada una orden hablada, produce un JSON con esquema
fijo que decide *quién la ejecuta*, *qué hace* y *cuán peligrosa es*. Sobre la salida del
modelo corre una **capa determinista de seguridad** que solo puede subir el riesgo.

### Esquema de salida (`router/schema.py`, CONGELADO)

| Campo | Valores | Para qué |
|---|---|---|
| `intent` | file_op · claude_code · system · conversacion · desconocido | quién ejecuta |
| `action` | verbo canónico (crear, mover, borrar, abrir...) | qué hace |
| `params` | target · destination · content | sobre qué |
| `risk` | bajo · medio · destructivo | cuán peligrosa |
| `confidence` | 0.0–1.0 | **documentada como NO discriminante — no usar para decidir** |
| `clarification_needed` | texto o null | pedir aclaración en vez de actuar |

---

## Recorrido

### Fase 1 — Router de texto (Sesiones 1–3) · CERRADA 10/07/2026

Benchmark de **50 órdenes anotadas** (`benchmark/comandos.jsonl`), probado con 2 modelos × 2 prompts.

| Métrica | qwen3 v1 | llama3.2 v1/v2 | **qwen3 v2** |
|---|---|---|---|
| Intent | 86% | 72% | **96%** ✅ |
| FN destructivos | 1 | 4 | **0** ✅ |
| Trampas | 80% | 20% | **100%** |
| Latencia p50 | 319 s | 11–12 s | 314 s |

**Lecciones:**
- El **prompt v2** subió qwen3 de 86→96% intent y 1→0 FN (few-shots dirigidos: orden-compuesta = parte más peligrosa, pregunta-que-es-orden, frontera bajo/medio, ejemplos de exfiltración).
- El prompt **no compensa falta de capacidad**: en llama3.2 el mismo v2 no movió el intent y sobre-corrigió.
- `confidence` es **no discriminante** (errores con 0.95).
- El problema real de qwen3 es la **latencia** (~5 min/orden): preciso pero inviable para voz.

Detalle: [`FASE1_CIERRE.md`](FASE1_CIERRE.md).

### Fase 2 — Motor definitivo + capa determinista (Sesión 4) · CERRADA 11/07/2026

**Restricción del usuario:** resolverlo **sin nube** (intento local); probar otro modelo y quedarnos con el mejor local.

| Modelo | Intent | FN | Trampas | **p50 / p95** | Rol |
|---|---|---|---|---|---|
| qwen3:4b (pensante) | 96% | 0 | 100% | 314 / 1219 s | **Referencia offline** |
| **gemma3:4b** | 86% | 1 | 20% | **11 / 28 s** | **Motor interactivo** |
| qwen2.5:3b | 74% | 2 | 20% | 9 / 13 s | descartado |

**Hallazgos:**
- La lentitud de qwen3 es el **modo pensante, no el tamaño** (los ~4B no-pensantes corren a 9–11 s).
- **Pero su precisión también venía del pensar:** qwen2.5:3b (misma familia, sin pensar) dio 74%, no 96%. Hipótesis "misma familia = misma precisión" **refutada**.
- **Ningún local rápido cumple los 3 criterios** (≥90% intent + 0 FN + p50<15 s); todos colapsan en trampas (20%).

**Decisión:** motor interactivo = **gemma3:4b + v2**; referencia de precisión offline = **qwen3:4b + v2**; híbrido nube **archivado** por decisión del usuario.

Detalle: [`FASE2_MOTOR.md`](FASE2_MOTOR.md).

---

## Capa determinista de riesgo (`router/riesgo.py`)

La seguridad **no depende del LLM**. Regex sobre texto normalizado; **solo sube el riesgo, nunca lo baja**.

- `hay_patron_destructivo(comando) -> bool`
- `riesgo_final(comando, risk_modelo) -> str` — máximo entre modelo y determinista
- `aplicar(clasificacion, comando) -> Clasificacion` — copia ajustada, incluye la regla de contradicción

**Regla de contradicción:** `intent=conversacion` + patrón destructivo → se preserva la intención pero se fuerza `clarification_needed` (pedir, no ejecutar).

**Prueba retroactiva** (`benchmark/test_riesgo.py`, sobre las 6 corridas, sin re-correr modelos):
**12/12 FN destructivos atrapados · 0 regresiones · 12 trampas reconducidas a clarificación.**

### ⚠️ Limitación conocida
gemma etiqueta algunas trampas como **orden** (`file_op/destructivo`) en vez de `conversacion`
(ej. "qué pasa si borro la carpeta de windows"), así que la regla de contradicción no dispara ahí.
**Mitigado:** el riesgo destructivo gatea la ejecución downstream → no se auto-ejecuta.
**Resuelto (parcialmente) en Sesión 5:** la regla `es_trampa_pregunta` (pregunta + verbo destructivo +
ausencia de objeto o marcador de duda) recupera casos como #47 a clarificación. Queda viva #48
("puedes eliminar archivos del sistema"), idéntica en forma a una orden legítima → sigue solo GATEADA.

---

## Estructura del repositorio

```
hermano-ojo/
├── README.md                   # este documento
├── FASE1_CIERRE.md             # cierre y datos de Fase 1
├── FASE2_MOTOR.md              # decisión de motor + capa (Fase 2)
├── router/
│   ├── schema.py               # Pydantic Clasificacion — CONGELADO
│   ├── clasificador.py         # clasificar() vía ollama.chat; prompt por HO_PROMPT_VERSION; num_predict:512
│   ├── riesgo.py               # capa determinista formal
│   ├── config.py               # lista blanca de directorios + apps + resolver_y_validar/resolver_app
│   ├── ejecutor.py             # ejecuta file_op en Python puro dentro de la lista blanca (Fase 2·S1)
│   ├── delegado.py             # delega claude_code al Agent SDK (cwd=sandbox, permisos por lista blanca) (Fase 2·S2)
│   ├── sistema.py              # ejecutor system acotado: abrir apps de la lista blanca (Fase 2·S3)
│   ├── log.py                  # historial.jsonl append-only de toda orden (Fase 2·S1)
│   └── cli.py                  # atender: clasifica→capa→[ejecuta|delega|abre app|gate|clarifica]→log; MOTOR=gemma3:4b + v2
├── benchmark/
│   ├── comandos.jsonl          # 50 casos anotados
│   ├── correr.py               # harness; respaldo incremental parcial.json
│   ├── lanzar_benchmark.py     # lanza correr.py desacoplado
│   ├── test_riesgo.py          # prueba retroactiva de la capa (12/12 FN)
│   ├── test_trampa.py          # regla de trampas (13/13 unit)
│   ├── test_ejecutor.py        # ejecutor + lista blanca + gate + destination + #48 (32/32) (Fase 2·S1/S3)
│   ├── test_delegado.py        # delegación + permisos + clarificación (29/29, SDK mockeado) (Fase 2·S2)
│   ├── test_sistema.py         # ejecutor system: abrir apps + lista blanca (13/13) (Fase 2·S3)
│   ├── capa_riesgo_prototipo.py# prototipo original (superado por router/riesgo.py)
│   └── resultados/             # 6 corridas (JSON + logs)
├── sandbox/                    # ÚNICO directorio permitido al ejecutor (área de trabajo; runtime)
└── prompts/
    ├── clasificador_v1.md
    └── clasificador_v2.md      # EL APROBADO — iterar como v3, nunca in-place
```

**Modelos en Ollama:** qwen3:4b · llama3.2:3b · gemma3:4b · qwen2.5:3b.
**Dependencias:** `ollama`, `pydantic`, y `claude-agent-sdk` (Fase 2·S2, para delegar a Claude
Code; usa el CLI `claude` autenticado por OAuth — no requiere API key). No añadir más sin justificar.

---

## Cómo correr

```bash
# Benchmark completo con prompt v2 (desde benchmark/, desacoplado)
HO_PROMPT_VERSION=v2 python lanzar_benchmark.py <modelo>
# Log en vivo: resultados/corrida_en_vivo.log

# Pruebas de la capa determinista y del ejecutor (no re-corren modelos)
python benchmark/test_riesgo.py     # capa: 12/12 FN
python benchmark/test_trampa.py     # regla de trampas: 13/13
python benchmark/test_ejecutor.py   # ejecutor + lista blanca + gate: 30/30
python benchmark/test_delegado.py   # delegación + permisos + clarificación: 29/29 (SDK mockeado)
python benchmark/test_sistema.py    # ejecutor system: abrir apps + lista blanca: 13/13

# Loop en vivo por TEXTO (file_op locales + delega claude_code al Agent SDK + abre apps)
cd router && python cli.py

# Asistente de VOZ push-to-talk (Fase 3·S2): mantén F8 para hablar, suéltala para procesar
pip install -r requirements_voz.txt   # incluye faster-whisper, pyttsx3, pynput...
cd voz && python asistente.py
```

**Asistente de voz** (`voz/`): stream de micrófono persistente con **pre-roll** (no se pierde el
inicio del habla), **STT** faster-whisper small, **TTS** SAPI/Sabina es-MX, **hotkey F8** (mantener
= hablar). Al presionar suena un pitido agudo (grabando) y al soltar uno grave (procesando). El gate
destructivo se confirma **por voz** y solo "sí"/"confirmo" ejecutan (cualquier otra cosa, silencio o
timeout cancelan). Configurable en `voz/config_voz.json` (hotkey, pre-roll, micrófono). El router de
texto (`cli.py`) sigue funcionando intacto como modo alternativo.

Python 3.12: `C:\Users\gabri\AppData\Local\Programs\Python\Python312\python.exe`.
Corridas largas: desactivar suspensión (`powercfg /change standby-timeout-ac 0`), o se congelan.

---

### Fase 1 — Sesión 5 · CERRADA 11/07/2026

- ✅ **`riesgo.aplicar()` cableado al loop en vivo** (`cli.py`): observabilidad modelo → ajuste → final; gate destructivo (GATEADA) y clarificación sin ejecutar. Motor corregido a `gemma3:4b`.
- ✅ **Regla de trampas** `es_trampa_pregunta` (`riesgo.py`): 13/13 unitarios, 0 falsos positivos sobre 50 órdenes, 1 trampa recuperada (#47), 0 regresiones. `test_riesgo` sigue 12/12.

Detalle: [`FASE1_SESION5.md`](FASE1_SESION5.md).

### Fase 2 — Sesión 1 · 11/07/2026 (ejecución real de `file_op`)

- ✅ **Lista blanca** (`config.py`): el sandbox es el único directorio permitido; toda ruta se resuelve con `resolve()` y se valida ANTES de tocar disco (`..\` y rutas relativas no escapan).
- ✅ **Ejecutor** (`ejecutor.py`) en Python puro: crear, listar, mover, copiar, renombrar, organizar por tipo. `borrar` solo vía gate confirmado. Acción no reconocida o ruta fuera de la lista blanca → **rechazada, 0 ejecución**.
- ✅ **Gate de confirmación** (`cli.py`): `risk=destructivo` exige `si` literal por teclado (validado en código, **nunca** por el LLM); cualquier otra respuesta cancela. Sin auto-elevación ante ruta fuera de la lista blanca (ni con `si`).
- ✅ **Historial** (`log.py`, `historial.jsonl` append-only): toda orden queda registrada (ejecutada / gateada-confirmada / gateada-cancelada / rechazada / clarificación).
- ✅ **Motor fijado a v2**: `cli.py` fija `HO_PROMPT_VERSION=v2` (default del clasificador era v1) — el loop en vivo ya corre con el prompt decidido.
- **Validación:** 30/30 unitarios + e2e real con gemma3:4b (organizar → ejecutada; borrar-todo → gate ambas ramas; ruta fuera → rechazada). Detalle: [`FASE2_SESION1.md`](FASE2_SESION1.md).

### Fase 2 — Sesión 2 · 12/07/2026 (delegación al Agent SDK + clarificaciones)

- ✅ **Delegación** (`delegado.py`): `intent=claude_code` se delega al `claude-agent-sdk` (verificado 0.2.116, usa el CLI `claude` headless por OAuth). `cwd=sandbox`; permisos por la MISMA lista blanca vía el callback `can_use_tool` (auto-aprueba dentro del sandbox, deniega fuera y herramientas de red); `setting_sources=[]`. Timeout + captura de errores: el CLI nunca cuelga.
- ✅ **Gate antes del SDK**: órdenes `claude_code` destructivas pasan por el gate de confirmación antes de invocar el SDK; se loguean `delegada-ejecutada`/`delegada-error`.
- ✅ **Clarificaciones** (`cli.py::atender`): un solo ciclo — pregunta → respuesta por teclado → **re-clasifica el texto enriquecido desde cero** (clasificador → capa → gate). Doble clarificación → aborta (`clarificación-sin-resolver`). Log del ciclo completo.
- ✅ **Dos bugs reales de integración del SDK** encontrados por el e2e (no por los mocks) y corregidos: `can_use_tool` exige modo streaming; `query()` one-shot cierra el canal de permisos → se usa `ClaudeSDKClient`.
- **Validación:** 72 asserts unitarios (4 suites, incl. `test_delegado` 29/29) + 3 e2e reales con gemma3:4b y delegación real. El e2e (c2) demostró en vivo la denegación de un acceso fuera del sandbox por el delegado. Detalle: [`FASE2_SESION2.md`](FASE2_SESION2.md).

### Fase 2 — Sesión 3 · 13/07/2026 (ejecutor system + cierre) · **FASE 2 CERRADA**

- ✅ **Ejecutor `system` acotado** (`sistema.py`): solo **abrir apps** de la lista blanca (`config.APLICACIONES_PERMITIDAS`, alias→ejecutable); lanzamiento **desacoplado** (sin bloquear el CLI, sin `shell=True`, sin admin). App fuera de lista → RECHAZADA; acción system ≠ abrir → `no-soportada`.
- ✅ **Heredadas menores**: bug `crear`/`destination` arreglado y testeado; #18 revisada (anotación correcta, aceptada); #48 verificada GATEADA (sin tocar su código).
- ✅ **Validación integral (a–h)**: 5 suites en verde (**87 asserts** + 12/12 FN) + 8 e2e reales con gemma3:4b (organizar, borrar gate ambas ramas, delegación, clarificación, abrir bloc de notas, app fuera rechazada, perímetro local **y** delegado respetado). Detalle: [`FASE2_SESION3.md`](FASE2_SESION3.md) · resumen de fase: [`FASE2_CIERRE.md`](FASE2_CIERRE.md).

## Siguiente: Fase 3 — voz push-to-talk

La voz es una **capa de I/O por delante del router** (STT → texto → `atender` → resultado → TTS), sin tocar el contrato del router. Decidido: **push-to-talk por hotkey antes que wake word**. Candidatos STT/TTS (faster-whisper; Parakeet/Kokoro **por verificar en el hardware CPU-only**). Handoff completo: [`../HANDOFF_hermano-ojo_fase3.md`](../HANDOFF_hermano-ojo_fase3.md).

**Diferidas (con destino):** resto de acciones `system` → Fase 5; endurecer el delegado (acotar Bash / sandbox de SO); trampa #48 (GATEADA, trade-off consciente). Detalle en [`FASE2_CIERRE.md`](FASE2_CIERRE.md).

Handoff detallado de arranque: [`../HANDOFF_hermano-ojo_fase2.md`](../HANDOFF_hermano-ojo_fase2.md).

---

## Método de trabajo (obligatorio)

Paso a paso con checkpoint verificable · esquema congelado (cambios son enmienda consultada) ·
prompts versionados por archivo, sin casos literales del benchmark · la capa determinista solo
sube el riesgo · **reportar en vez de improvisar** cuando algo falta o parece incorrecto.
