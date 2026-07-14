# FASE 3 — CIERRE: voz push-to-talk completa (STT + TTS + eventos + fondo)

> **Periodo:** 13/07/2026 (Sesiones 1–3) · **Hardware:** i5-8250U, 16 GB, CPU-only.
> La voz quedó como **capa de I/O delante del router**: el contrato de Fases 1–2
> (clasificador → capa de riesgo → gate → ejecutores/delegado) no se modificó.

---

## 1. Qué quedó funcionando al cerrar la fase

- **Pipeline push-to-talk end-to-end** (`voz/`): mic persistente 16 kHz con **pre-roll**
  (ring buffer, F8 vía pynput, pitidos) → **faster-whisper small** (STT, cargado 1 vez) →
  router intacto → **SAPI/Sabina es-MX** (TTS bloqueante, canal único).
- **Gate por voz estricto**: solo "sí"/"confirmo" ejecutan; silencio/timeout 15 s/vacío/otra
  palabra/error de STT **cancelan**. *Un STT que oye mal solo cancela de más, jamás aprueba
  de más* — validado en vivo (S2). Clarificación por voz: 1 ciclo, doble/timeout → aborta.
- **Pre-roll resolvió el hallazgo de seguridad de S1**: el verbo inicial ("borrar") ya no se
  pierde al arrancar la captura; #17 llegó GATEADA en vivo.
- **Cola de eventos + anuncios proactivos** (S3): el trabajo en fondo publica; el loop
  **solo anuncia en IDLE** (el evento espera; nunca interrumpe). Anuncios al historial con
  `canal='proactivo'`.
- **Delegación asíncrona** (S3): `claude_code` post-gate corre en un hilo con respuesta
  inmediata ("va, se lo encargué…"); al terminar anuncia el resultado real. **UNA** tarea en
  fondo a la vez; las locales sí corren en paralelo. Denegaciones del delegado (política
  intacta) ahora **se anuncian** (`acceso_denegado_delegado`). Cierre limpio = avisar y esperar.
- **Matching difuso de apps** (S3): alias fonéticos ("blog de notas"→notepad) + difflib con
  umbral conservador 0.85, SOLO hacia la lista blanca; en la duda rechaza.

## 2. Números de la fase

- **STT** (20 audios reales, S1): fw-small WER 0.149 / p50 2.6 s (elegido); pipeline
  voz→clasificador 85% intent vs 90% texto perfecto.
- **TTS** (S1): SAPI/Sabina 0.15 s (elegido default); Kokoro más natural pero 1.39 s (diferido).
- **Latencia en vivo** (S2, 12 órdenes): simple ≈16 s p50; con 2ª ronda de voz ≈37 s;
  delegación síncrona 71 s → **en S3 la delegación responde de inmediato** (el SDK ya no
  bloquea el loop; el resultado llega como anuncio).
- **Tests al cierre: 7/7 suites verdes, 0 regresiones** — riesgo 12/12 FN, trampa 13,
  ejecutor 32, delegado 31, sistema 25, voz 18, eventos 31.
- **Validación en vivo S3 (a–e): HECHA con Gabriel** (números en `FASE3_SESION3.md`):
  a/b/c/e ✅ directo; d destapó 2 bugs reales del cierre (TTS pegado por Ctrl+C; el Ctrl+C
  de consola mata al delegado hijo) — corregidos/documentados con unitarios nuevos.
  8 anuncios proactivos hablados en vivo, siempre en IDLE, nunca encima de una orden.

## 3. Diferidos (con destino explícito)

| Diferido | Qué es | Destino |
|---|---|---|
| Conversación real | `intent=conversacion` hoy solo dice "no es ejecutable"; responder de verdad exige LLM conversacional | **Fase 5** |
| Permisos por voz | aprobar ampliaciones de perímetro/lista blanca hablando — hoy prohibido a propósito | **Fase 5** |
| Wake word | hoy push-to-talk F8 (decidido: hotkey antes que wake word) | **Fase 5** |
| Kokoro TTS | voz más natural (calificó arriba con Sabina); 1.39 s en CPU | **Fase 4** (junto a la UI, como opción configurable) |
| system: volumen/brillo/apagar | el ejecutor system solo abre apps | **Fase 5** |
| Endurecer `Bash` del delegado | no se acota por ruta (sin sandbox de SO en Windows) | **Fase 5** (trade-off aceptado y documentado desde F2S2) |
| Trampa #48 | "puedes eliminar archivos del sistema" no se recupera como trampa; queda GATEADA por riesgo | trade-off consciente (desde F1S5) |

## 4. Estado del proyecto al cerrar Fase 3

Router de texto (Fases 1–2) + capa de voz completa (Fase 3): gemma3:4b + prompt v2 +
capa determinista; ejecutores file_op/system acotados por listas blancas; delegación al
Agent SDK con permisos por callback; historial JSONL con canal voz/proactivo y
transcripción cruda. **Siguiente = Fase 4 = UI (pywebview)** — ver
`C:\Proyectos\HANDOFF_hermano-ojo_fase4.md`: la UI y la voz **comparten el mismo
orquestador de estados** (decisión ya tomada).
