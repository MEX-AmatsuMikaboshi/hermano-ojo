# FASE 2 — SESIÓN 2

> **Fecha:** 12/07/2026
> **Objetivo:** cerrar las dos rutas que faltaban del flujo:
> **(A)** `intent=claude_code` → delegar de verdad vía Agent SDK; **(B)** `clarification_needed`
> → pedir la aclaración y re-clasificar.
> **Resultado:** ambos entregados y validados con números reales (72 asserts unitarios + 3 e2e
> reales con gemma3:4b y delegación real al SDK).

---

## Verificación previa del SDK (antes de escribir código)

Como pedía el brief, se verificó el entorno **antes** de programar a ciegas:
- Agent SDK de Python **no estaba instalado**; el CLI `claude` **sí** (v2.1.207, npm global).
- No hay `ANTHROPIC_API_KEY`, pero `~/.claude/.credentials.json` tiene `claudeAiOauth`: el CLI
  está autenticado por OAuth de Claude.ai. El SDK delega en ese CLI headless → **no requiere API key**.
- Se instaló `claude-agent-sdk` **0.2.116** (justificado: es el objetivo de la sesión) y se
  **introspeccionó su API real** del paquete (no de memoria): `query()`/`ClaudeSDKClient`,
  `ClaudeAgentOptions` (`cwd`, `can_use_tool`, `permission_mode`, `setting_sources`, `max_turns`),
  `PermissionResultAllow/Deny`, y los tipos de mensaje (`ResultMessage.result/.is_error/.num_turns`).
- **Smoke real** de una llamada headless (`LISTO`, `is_error=False`) confirmó la auth antes de construir.

Dependencia nueva: `claude-agent-sdk` (requiere el CLI `claude` autenticado; sin API key en este equipo).

---

## Objetivo A — Delegación vía Agent SDK (`router/delegado.py`)

Adaptador que delega órdenes `claude_code` al SDK. Contrato del brief, implementado:
- **cwd = sandbox**: el delegado trabaja en el mismo directorio que el ejecutor local.
- **Permisos = misma lista blanca**, vía el callback `can_use_tool` del SDK (autoridad única, con
  `setting_sources=[]` para no heredar allowlists del usuario). `evaluar_permiso` (pura, testeable)
  auto-aprueba herramientas del conjunto seguro cuyas rutas caen dentro del sandbox
  (`config.resolver_y_validar`, la MISMA del ejecutor) y **deniega** todo lo demás (rutas fuera,
  herramientas de red como WebFetch/WebSearch).
- **Gate primero**: las órdenes destructivas pasan por el gate ANTES de invocar el SDK (lo hace
  `cli.procesar`).
- **Retorno**: `ResultadoDelegado(ok, estado, resumen, detalles)` con estado
  `delegada-ejecutada` / `delegada-error`; **timeout** y captura de excepciones: el CLI nunca cuelga
  ni revienta al caller.

### Dos bugs reales encontrados por el e2e (no por los unitarios)
Los unitarios mockean el SDK, así que estos solo aparecieron al delegar de verdad:
1. **`can_use_tool` exige modo streaming**: con `prompt` como `str`, el SDK lanza
   `ValueError: can_use_tool callback requires streaming mode`. → el prompt debe ir como `AsyncIterable`.
2. **`query()` one-shot cierra stdin** tras el prompt; cuando el delegado pide permiso por el mismo
   canal, este ya está cerrado → cada tool falla con **"Stream closed"** (se veían denegaciones
   espurias). → se cambió a **`ClaudeSDKClient`** (connect → query → receive_response → disconnect),
   que mantiene el canal bidireccional abierto. Con eso los permisos se resuelven correctamente.

Valor del método: el e2e real destapó lo que el mock no podía.

---

## Objetivo B — Resolución de clarificaciones (`router/cli.py::atender`)

Un **solo** ciclo de repregunta, sin diálogo multiturno:
1. Estado `CLARIFICACION` → mostrar la pregunta → leer respuesta por teclado.
2. Texto enriquecido = `"{orden}. Aclaración: {respuesta}"`.
3. **RE-CLASIFICAR desde cero** (clasificador → capa → gate). Sin parchear el JSON original; la
   invariante de la capa intacta.
4. Si la re-clasificación **vuelve** a pedir aclaración → no itera: aborta y registra
   `clarificación-sin-resolver`.
5. Log del ciclo completo: `orden_original`, `pregunta`, `respuesta`, clasificación final, desenlace.

### Hallazgo de diseño reportado
Las trampas que disparan `es_trampa_pregunta` llevan siempre un **verbo destructivo** → la capa sube
`risk=destructivo` → `decision_despacho` da **GATEADA** (el gate tiene prioridad sobre la
clarificación, decisión de Fase 1). Por tanto una **trampa destructiva no entra al ciclo de
clarificación**: va al gate. El ciclo se alcanza con órdenes **ambiguas no destructivas** (falta un
dato). El e2e (b) usa ese caso real, que es el que ejercita el ciclo.

---

## Cableado en el CLI (`router/cli.py`)

`atender` orquesta: clasifica → capa → (ciclo de clarificación si aplica) → `procesar`.
`procesar` despacha según intent post-capa:
- **LISTA** → `file_op`: ejecutor local · `claude_code`: delega.
- **GATEADA** (destructivo) → confirma por teclado (`si` literal) → ejecuta/delega, o cancela.
- La delegación siempre loguea `delegada-ejecutada`/`delegada-error` (aun bajo gate confirmado);
  el gate cancelado loguea `gateada-cancelada` **sin** invocar el SDK.
Observabilidad de fases previas conservada (`observar` = render modelo→ajuste→final).

---

## Validación con números reales

### Unitarios — 4 suites en verde, 0 regresiones
| Suite | Resultado |
|---|---|
| `test_riesgo.py` | PASS — 12/12 FN destructivos, 0 regresiones |
| `test_trampa.py` | PASS — 13/13 |
| `test_ejecutor.py` | PASS — 30/30 |
| **`test_delegado.py`** (nuevo) | PASS — 29/29: política de permisos (dentro/fuera/red), construcción de invocación (cwd, `setting_sources=[]`, callback), delegar con SDK mockeado (éxito/is_error/timeout/excepción → nunca cuelga), CLI (LISTA y gate cancelado/confirmado), ciclo de clarificación (resuelve / doble→aborta) |

### End-to-end real (gemma3:4b + delegación real al SDK) — `historial.jsonl`

| # | Orden | intent/decisión | Estado | Efecto real |
|---|---|---|---|---|
| a | `crea un script python en la sandbox que liste sus archivos por tamaño` | claude_code / LISTA | **delegada-ejecutada** | SDK creó `list_files_by_size.py` en sandbox y lo ejecutó (3 turnos, $0.062, 0 denegaciones) |
| b | `mueve el archivo a la carpeta sub` + aclaración `el archivo notas.txt` | file_op / CLARIFICACION→LISTA | **ejecutada** | ciclo real: pregunta → respuesta → re-clasifica → `notas.txt` movido a `sub/` |
| c1 | `revisa el script y borra las lineas de codigo que no se usen` | claude_code / GATEADA | **gateada-cancelada** (`no`) | no se invocó el SDK |
| c2 | (misma orden) | claude_code / GATEADA | **delegada-ejecutada** (`si`) | SDK analizó el script; **intentó leer `C:\Users\gabri\...` (fuera del sandbox) → DENEGADO por la política**; concluyó sin borrar (5 turnos, $0.078, 1 denegación) |

El caso **c2 demuestra en vivo** que la lista blanca acota al delegado: un intento de lectura fuera
del sandbox fue denegado por `can_use_tool` y el delegado se adaptó.

`historial.jsonl` registra las 4 órdenes con estado, contexto del ciclo de clarificación (b) y
detalles de delegación (a, c2).

---

## Criterio de cierre — cumplido
- [x] `delegado.py`: adaptador del SDK con API verificada del paquete; cwd=sandbox; permisos por
      lista blanca vía `can_use_tool`; timeout y captura de errores.
- [x] `cli.py`: `claude_code` → delega (LISTA y gate); ciclo único de clarificación con
      re-clasificación; observabilidad conservada.
- [x] `test_delegado.py` (SDK y clasificador mockeados) + suites previas en verde (72 asserts).
- [x] 3 e2e reales (delegación, clarificación, gate+delegación ambas ramas) con salida y coste.
- [x] `historial.jsonl` refleja todo.
- [x] **Sin tocar** `schema.py`, `riesgo.py` ni el prompt del clasificador. Lista blanca no ampliada.

## Archivos
- **Nuevos:** `router/delegado.py`, `benchmark/test_delegado.py`, `FASE2_SESION2.md`.
- **Modificados:** `router/cli.py` (atender + branch por intent + delegación), `router/log.py`
  (`extra` para contexto de ciclo/delegación), `README.md`.
- **No tocados** (prohibido): `schema.py`, `riesgo.py`, prompts del clasificador.
- **Dependencia nueva:** `claude-agent-sdk` 0.2.116.

## Limitaciones vivas
1. **Bash del delegado** se auto-aprueba con cwd=sandbox pero su comando no se acota por ruta
   (bloquear `cd ..` exigiría sandbox de SO, no disponible en Windows CPU-only). El sandbox es
   desechable y la orden ya pasó la capa de riesgo; trade-off consciente de esta fase.
2. El delegado usa el **modelo por defecto del CLI** (no gemma local); cada delegación tiene coste
   real (~$0.04–0.08 en estas pruebas). Ajustable con `model=` si se quiere abaratar.
3. Heredadas: `crear` ignora `destination`; #48 y #18 de Fase 1.

## Reproducir
```bash
PY="C:/Users/gabri/AppData/Local/Programs/Python/Python312/python.exe"
"$PY" benchmark/test_delegado.py    # 29/29 (SDK y clasificador mockeados, sin red)
"$PY" benchmark/test_ejecutor.py    # 30/30
"$PY" benchmark/test_trampa.py      # 13/13
"$PY" benchmark/test_riesgo.py      # 12/12 FN
# loop en vivo (delega claude_code al SDK; requiere CLI `claude` autenticado):
cd router && HO_PROMPT_VERSION=v2 "$PY" cli.py
```
