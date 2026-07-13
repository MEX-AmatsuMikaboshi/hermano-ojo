# FASE 2 — CIERRE

> **Fecha de cierre:** 13/07/2026 · **Tag:** `fase2-cierre`
> **Alcance de la fase:** convertir el router de texto (Fase 1) en un **ejecutor real** con
> perímetro de seguridad: file_ops locales, delegación a Claude Code, resolución de
> clarificaciones, y control de la computadora (abrir apps) — todo dentro de una lista blanca,
> con gate de confirmación para lo destructivo.

---

## Qué se construyó (Sesiones 1–3)

| Sesión | Entregable | Estado |
|---|---|---|
| **1** | Ejecutor local de `file_op` (Python puro) + lista blanca de directorios (solo `sandbox/`) + gate destructivo + `historial.jsonl` | ✅ |
| **2** | Delegación de `intent=claude_code` al **Agent SDK** (cwd=sandbox, permisos por lista blanca vía `can_use_tool`) + resolución de `clarification_needed` (un ciclo, re-clasifica) | ✅ |
| **3** | Ejecutor `system` acotado (abrir apps de lista blanca) + heredadas menores + validación integral | ✅ |

## Arquitectura final del router

```
orden (texto) -> clasificador (gemma3:4b + prompt v2)
             -> capa de riesgo (riesgo.aplicar: solo sube riesgo / fuerza clarificación)
             -> cli.atender:
                  CLARIFICACION -> pregunta -> re-clasifica (1 ciclo) -> despacho | aborta
                  GATEADA (destructivo) -> confirmación por teclado ('si' literal) -> despacho | cancela
                  LISTA -> despacho
             -> despacho por intent:
                  file_op     -> ejecutor.py (crear/listar/mover/copiar/renombrar/organizar/borrar)
                  claude_code -> delegado.py (Agent SDK, cwd=sandbox, permisos acotados)
                  system      -> sistema.py (abrir apps de lista blanca; resto: no-soportada)
             -> log.py (historial.jsonl append-only)
```

**Invariantes de seguridad (mantenidas toda la fase):**
- La capa de riesgo **solo sube** el riesgo o fuerza clarificación; nunca baja ni desbloquea.
- **Nada** se ejecuta/delega fuera de la lista blanca (`sandbox/`): rutas normalizadas con
  `resolve()` antes de validar; el delegado hereda la misma lista blanca vía `can_use_tool`.
- Lo **destructivo** pasa por gate de confirmación por **teclado** (nunca del LLM) antes de actuar.
- El gate tiene prioridad sobre la clarificación.

## Números finales

- **Tests:** 5 suites en verde — `test_riesgo` (12/12 FN), `test_trampa` (13/13),
  `test_ejecutor` (32/32), `test_delegado` (29/29), `test_sistema` (13/13) = **87 asserts** + 12/12 FN.
- **E2E reales (gemma3:4b + delegación + system):** organizar, borrar (gate ambas ramas), delegación
  (creó y ejecutó un script en el sandbox), clarificación (ciclo real), abrir bloc de notas, app
  fuera de lista rechazada, perímetro respetado **local y delegado** (delegado denegado al leer fuera).
- **Motor:** gemma3:4b + prompt v2 (p50 ~11 s), `qwen3:4b` referencia offline. 100% local para
  clasificar; delegación usa el CLI `claude` (OAuth, sin API key), coste real ~$0.04–0.08/orden.

## Contratos estables (para construir encima en Fase 3+)

- **`schema.py` CONGELADO** — `Clasificacion(intent, action, params{target,destination,content},
  risk, confidence, clarification_needed)`. `confidence` NO discrimina (no usar).
- **`riesgo.aplicar(clasificacion, comando) -> Clasificacion`** — único punto de la capa determinista.
- **`cli.atender(comando, clasificar_fn, leer, base, permitidos, historial, delegar_fn, observar)`**
  — orquesta el flujo completo; `procesar` despacha por intent; `decision_despacho` da
  GATEADA/CLARIFICACION/LISTA.
- **`config`** — `DIRECTORIOS_PERMITIDOS` (solo sandbox), `APLICACIONES_PERMITIDAS`,
  `resolver_y_validar`, `resolver_app`.
- **Ejecutores** — `ejecutor.ejecutar` (file_op), `sistema.ejecutar_system` (abrir apps),
  `delegado.delegar` (claude_code). Todos devuelven un resultado estructurado, nunca cuelgan.

## Limitaciones vivas y su destino

| Limitación | Estado | Destino |
|---|---|---|
| Acciones `system` más allá de abrir apps (volumen, brillo, apagar) | no soportadas (estado `no-soportada`) | **Fase 5** |
| `Bash` del delegado no acotado por ruta (solo cwd=sandbox); sin sandbox de SO | trade-off consciente (sandbox desechable, orden ya pasó la capa) | **Endurecimiento diferido** (documentado) |
| Delegado usa modelo default del CLI (coste real por orden) | funcional | ajustar `model=` para abaratar cuando importe |
| Trampa #48 (`"puedes eliminar archivos del sistema"`) no se recupera a clarificación | protegida por gate (GATEADA) | trade-off consciente; revisar con datos reales |
| `target`/`destination` sin resolución semántica de lenguaje natural | alias conocidos + ruta relativa al sandbox | mejora futura |
| Lista blanca de directorios = solo `sandbox/` | por diseño de esta fase | ampliar es decisión explícita del usuario |

## Siguiente fase

**Fase 3 = voz push-to-talk** (STT/TTS, hotkey). Handoff: `../HANDOFF_hermano-ojo_fase3.md`.
El router de texto está completo y estable; la Fase 3 le pone entrada/salida de voz por delante,
sin tocar el contrato del router.
