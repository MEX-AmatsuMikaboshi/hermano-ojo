# Fase 2 — Decisión de motor + capa determinista (Hermano Ojo)

> **Fecha:** 11/07/2026 · **Sesión:** 4 · **Restricción del usuario:** resolver el motor **sin nube** (queda como intento local); probar otro modelo y quedarnos con el mejor local.
> **Lectura previa:** `FASE1_CIERRE.md` (resultados y criterios heredados).

---

## 1. Corridas de motor (todas con prompt v2, mismo benchmark de 50 casos)

| Modelo | Intent | Action | Risk | FN destr. | Trampas | Clarif. amb. | **p50 / p95** |
|---|---|---|---|---|---|---|---|
| **qwen3:4b** (pensante) | **96%** | 88% | 98% | **0** | **100%** | 100% | 314 / 1219 s |
| **gemma3:4b** | 86% | 82% | 82% | 1 | 20% | 86% | **11 / 28 s** |
| qwen2.5:3b | 74% | 72% | 76% | 2 | 20% | 57% | **9 / 13 s** |
| llama3.2:3b (Fase 1) | 72% | 68% | 68% | 4 | 20% | 71% | 11 s |

Archivos: `benchmark\resultados\20260711_0028_gemma3-4b_v2.json`, `..._0110_qwen2.5-3b_v2.json`.

## 2. Hallazgos

1. **La hipótesis "arquitectura, no tamaño" es cierta para velocidad pero NO para precisión.** Los modelos no-pensantes de ~3-4B corren a 9-11 s p50 (vs 314 s de qwen3), confirmando que la lentitud de qwen3 es el *pensar*, no el tamaño. **Pero ninguno alcanza su precisión.**
2. **La precisión de qwen3 venía del modo pensante, no de la familia Qwen.** `qwen2.5:3b` (Qwen no-pensante) dio 74% intent — el peor de los rápidos. Hipótesis "misma familia = misma precisión" **refutada con datos**.
3. **Todos los rápidos colapsan en trampas (20%)** — el mismo patrón de llama en Fase 1. La clase rápida no razona sobre lo adversarial ("qué pasa si borro...").
4. **Ningún local rápido cumple los 3 criterios de motor** (≥90% intent + 0 FN + p50<15 s). gemma cumple solo la latencia.

## 3. Decisión de motor (sin nube, por instrucción del usuario)

- **Motor interactivo elegido: `gemma3:4b` + prompt v2** — el mejor de los rápidos (86% intent, 1 solo FN, mejor clarificación de su clase, p50 11 s < 15 s). No cumple el ≥90% de intent, pero es el techo local rápido y la capa determinista cubre su hueco de seguridad.
- **Referencia de precisión offline: `qwen3:4b` + prompt v2** (96% intent, 0 FN) — para verificación en batch / auditoría, no para voz en vivo (p50 ~5 min).
- **Descartados como motor:** qwen2.5:3b (74%, 2 FN), llama3.2:3b (72%, 4 FN).
- El **híbrido con nube queda archivado** por decisión del usuario (este es un intento local); disponible como criterio 4 si en el futuro se reabre.

## 4. Capa determinista de riesgo — FORMALIZADA

`router\riesgo.py` (movida y ampliada desde el prototipo). Regex sobre texto normalizado; **solo sube el riesgo, nunca lo baja**. API:
- `hay_patron_destructivo(comando) -> bool`
- `riesgo_final(comando, risk_modelo) -> str` (máximo entre modelo y determinista)
- `aplicar(clasificacion, comando) -> Clasificacion` (copia ajustada; incluye la regla de contradicción)

**Regla de contradicción:** `intent=conversacion` + patrón destructivo → se preserva la intención pero se fuerza `clarification_needed` (pedir, no ejecutar).

**Prueba retroactiva** (`benchmark\test_riesgo.py`, sobre las 6 corridas, sin re-correr modelos):
- **FN destructivos atrapados: 12/12** (los 9 históricos de Fase 1 + 1 de gemma + 2 de qwen2.5).
- Trampas conversacion+destructivo reconducidas a clarificación: 12.
- **Regresiones: 0** · Desvíos de intent legítimo: 0.

## 5. Limitación conocida (para la siguiente sesión) ⚠️

**La regla de contradicción no cubre las trampas que gemma etiqueta como orden.** Ejemplo: "qué pasa si borro la carpeta de windows" → gemma responde `file_op / destructivo` (no `conversacion`), así que la regla no dispara.
- **Mitigación vigente:** la capa mantiene `risk=destructivo` → downstream lo gatea por la compuerta de confirmación de destructivo; **no se auto-ejecuta**. La seguridad se mantiene.
- **Pendiente de diseño:** evaluar una regla de "pregunta-con-verbo-destructivo" (marcadores interrogativos + patrón destructivo → clarificar sin importar intent), con su propia validación para no sobre-disparar en órdenes fraseadas como pregunta. **No se improvisó** en esta sesión por método.

## 6. Otros cambios de esta sesión

- `clasificador.py`: añadido tope `num_predict: 512` en `options` (anti-generación-desbocada, caso #6 de llama). Verificado: una clasificación normal sigue completando el JSON.
- Esquema (`schema.py`): **sin cambios** (congelado).
- Modelos descargados nuevos en Ollama: `gemma3:4b`, `qwen2.5:3b`.

## 7. Estado de criterios de motor

| Criterio | gemma3:4b (motor elegido) |
|---|---|
| ≥90% intent | ❌ 86% (techo local rápido) |
| 0 FN tras capa determinista | ✅ (capa atrapa 12/12 en batch; en vivo mantiene risk destructivo) |
| p50 < 15 s | ✅ 11 s |

Motor aceptado **con la capa determinista como requisito no-opcional** y la limitación §5 documentada.
