# Hermano Ojo

Copiloto de voz para Windows que escucha órdenes en español informal y las enruta hacia
Claude Code. Se construye en 5 fases. Este README es el mapa maestro del proyecto: el
recorrido hecho, el estado actual y lo pendiente. El detalle de cada fase está en su
propio documento (ver §Documentos).

> **Última actualización:** 11/07/2026 (cierre de **Fase 1**, Sesión 5: capa cableada al loop + regla de trampas).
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
│   └── cli.py                  # loop en vivo: cablea riesgo.aplicar + gate + observabilidad; MOTOR=gemma3:4b
├── benchmark/
│   ├── comandos.jsonl          # 50 casos anotados
│   ├── correr.py               # harness; respaldo incremental parcial.json
│   ├── lanzar_benchmark.py     # lanza correr.py desacoplado
│   ├── test_riesgo.py          # prueba retroactiva de la capa (12/12 FN)
│   ├── capa_riesgo_prototipo.py# prototipo original (superado por router/riesgo.py)
│   └── resultados/             # 6 corridas (JSON + logs)
└── prompts/
    ├── clasificador_v1.md
    └── clasificador_v2.md      # EL APROBADO — iterar como v3, nunca in-place
```

**Modelos en Ollama:** qwen3:4b · llama3.2:3b · gemma3:4b · qwen2.5:3b.
**Dependencias:** `ollama`, `pydantic` (no añadir más sin justificar).

---

## Cómo correr

```bash
# Benchmark completo con prompt v2 (desde benchmark/, desacoplado)
HO_PROMPT_VERSION=v2 python lanzar_benchmark.py <modelo>
# Log en vivo: resultados/corrida_en_vivo.log

# Prueba de la capa determinista (retroactiva, no re-corre modelos)
python benchmark/test_riesgo.py
```

Python 3.12: `C:\Users\gabri\AppData\Local\Programs\Python\Python312\python.exe`.
Corridas largas: desactivar suspensión (`powercfg /change standby-timeout-ac 0`), o se congelan.

---

### Fase 1 — Sesión 5 · CERRADA 11/07/2026

- ✅ **`riesgo.aplicar()` cableado al loop en vivo** (`cli.py`): observabilidad modelo → ajuste → final; gate destructivo (GATEADA) y clarificación sin ejecutar. Motor corregido a `gemma3:4b`.
- ✅ **Regla de trampas** `es_trampa_pregunta` (`riesgo.py`): 13/13 unitarios, 0 falsos positivos sobre 50 órdenes, 1 trampa recuperada (#47), 0 regresiones. `test_riesgo` sigue 12/12.

Detalle: [`FASE1_SESION5.md`](FASE1_SESION5.md).

## Pendiente (Fase 2 — ejecución real)

1. **Confirmar con el usuario el alcance de la Fase 2** (el plan maestro de las 5 fases lo tiene el usuario) antes de construir el ejecutor.
2. **Ejecutor real de `file_op`** + **compuerta de confirmación** para `risk=destructivo` (hoy solo marcado GATEADA).
3. **Delegación a Claude Code** para `intent=claude_code` y **resolución de `clarification_needed`** (loop de repregunta).
4. Limitaciones vivas: trampa #48 no recuperable (misma forma que orden legítima); anotación #18 pendiente.

Handoff detallado de arranque: [`../HANDOFF_hermano-ojo_fase2.md`](../HANDOFF_hermano-ojo_fase2.md).

---

## Método de trabajo (obligatorio)

Paso a paso con checkpoint verificable · esquema congelado (cambios son enmienda consultada) ·
prompts versionados por archivo, sin casos literales del benchmark · la capa determinista solo
sube el riesgo · **reportar en vez de improvisar** cuando algo falta o parece incorrecto.
