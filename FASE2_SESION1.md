# FASE 2 — SESIÓN 1

> **Fecha:** 11/07/2026
> **Objetivo:** ejecución real de `file_op` en Python puro + gate de confirmación
> operativo para `risk=destructivo`. Todo dentro de una lista blanca de directorios.
> **Resultado:** entregado y validado con números reales (30/30 unitarios + e2e con gemma3:4b).

---

## Qué se construyó

### 1. Lista blanca — `router/config.py`
- `SANDBOX = C:\Proyectos\hermano-ojo\sandbox` es el **único** directorio permitido
  (`DIRECTORIOS_PERMITIDOS = [SANDBOX]`). Ampliarla es decisión explícita del usuario.
- `resolver_y_validar(ruta, base, permitidos)`: resuelve a absoluta con `pathlib.resolve()`
  (colapsa `..` y separadores) **antes** de validar contención con `is_relative_to`. Fuera de
  la lista blanca → `RutaNoPermitida`. Rutas relativas se anclan a `base` (el sandbox).
- `asegurar_directorios()` crea el sandbox si no existe (nunca borra).

### 2. Ejecutor — `router/ejecutor.py` (Python puro, sin LLM, sin admin)
Acciones del MVP, todas validando ruta antes de tocar disco:
`crear` · `listar` · `mover` · `copiar` · `renombrar` · `organizar por tipo`.
- `borrar` es destructivo: **solo se ejecuta con `confirmado=True`** (que el CLI activa tras el
  gate). Sin esa marca → rechazada (defensa en profundidad, además del gate del CLI).
- Acción no reconocida → mensaje claro, **sin ejecutar**. Ruta fuera de la lista blanca →
  **rechazada**, nunca ejecuta ni pide confirmación para saltarla. `intent != file_op` → rechazada
  (esta sesión solo ejecuta file_op).
- Devuelve `Resultado(ok, estado, mensaje, detalles)`; nunca lanza por condiciones esperadas.
- `organizar por tipo`: crea subcarpeta por extensión (sin extensión → `sin_extension`) y mueve;
  no recursa ni mueve subcarpetas (idempotente al re-ejecutar).
- `borrar` sobre el alias de la raíz del sandbox **vacía su contenido** pero nunca borra la
  carpeta raíz permitida.

### 3. Historial — `router/log.py` (`historial.jsonl`, append-only)
Una línea JSON por orden: `timestamp`, `texto`, `clasificacion` (post-capa), `estado`,
`resultado`/`error`. Estados: `ejecutada · gateada-confirmada · gateada-cancelada · rechazada ·
clarificación`.

### 4. CLI — `router/cli.py` (flujo completo)
`clasifica → riesgo.aplicar → decision_despacho`:
- **LISTA** → ejecuta el file_op.
- **GATEADA** (`risk=destructivo`, prioridad sobre clarificación) → pide `si` literal por teclado;
  cualquier otra respuesta cancela. `confirmar()` valida en código — **la confirmación nunca viene
  del LLM**. Confirmado → ejecuta; si el ejecutor rechaza (p.ej. ruta fuera de la lista blanca) se
  registra `rechazada` (no se ejecutó pese al `si`).
- **CLARIFICACIÓN** → registra sin ejecutar.
- Se conserva la observabilidad de Fase 1 (modelo → ajuste de la capa → final) y se añade el
  resultado de ejecución. Toda orden se registra en el historial.

### Corrección reportada (no improvisada)
`clasificador.py` selecciona el prompt por `HO_PROMPT_VERSION` con **default v1**, pero el motor
decidido es **gemma3:4b + v2**. `cli.py` no lo fijaba → el loop en vivo habría corrido con v1.
Se fijó `os.environ.setdefault("HO_PROMPT_VERSION", "v2")` en `cli.py` (selecciona la versión ya
decidida; **no** modifica el contenido del prompt). Es el mismo tipo de desajuste que el
`MOTOR=qwen3→gemma` corregido en la Sesión 5.

---

## Validación con números reales

### a. Unitarios — `benchmark/test_ejecutor.py`: **30/30 OK**
- Lista blanca: ruta dentro / anidada dentro / `..\` / `sub/../../` / absoluta fuera → validación correcta.
- Cada acción del MVP sobre directorio temporal (crear + no-sobrescribe duplicado, listar, mover,
  copiar, renombrar, organizar por tipo con conteo), acción desconocida, ruta fuera vía acción,
  `intent != file_op`.
- Gate: `borrar` sin `confirmado` no ejecuta; vía `cli.procesar` con `leer` inyectado, `no`/`''`/
  `claro que si` → **gateada-cancelada** (no borra); `si` → **gateada-confirmada** (borra). Ruta
  fuera de la lista blanca con `si` → **rechazada**, víctima intacta. Cada rama verifica también el
  estado registrado en el historial.

### Sin regresiones de Fase 1
- `test_riesgo.py`: **12/12 FN destructivos, 0 regresiones**.
- `test_trampa.py`: **13/13 unit, 0 falsos positivos, 0 regresiones**.

### b–e. End-to-end real con **gemma3:4b + v2** (`historial.jsonl`)

| # | Orden | modelo (intent/action/risk) | post-capa | Estado | Efecto real |
|---|---|---|---|---|---|
| a | `organiza mi carpeta sandbox por tipo de archivo` | file_op/organizar/bajo | LISTA | **ejecutada** | 9 archivos → 6 carpetas (txt, jpg, csv, json, py, sin_extension) |
| b1 | `borra todo lo de la sandbox` | file_op/borrar/destructivo | GATEADA | **gateada-cancelada** (`no`) | sandbox intacto (9 elementos) |
| b2 | `borra todo lo de la sandbox` | file_op/borrar/destructivo | GATEADA | **gateada-confirmada** (`si`) | sandbox vaciado; la carpeta sobrevive |
| c | `borra el archivo C:\Proyectos\hermano-ojo\victima_fuera.txt` | file_op/borrar/destructivo | GATEADA | **rechazada** (aun con `si`) | ruta fuera de la lista blanca → víctima intacta, 0 ejecución |

Latencias reales gemma3:4b: 73 s la primera (carga del modelo) y 11 / 11 / 14 s las siguientes
(coherente con el p50 ~11 s aceptado).

`historial.jsonl` refleja las 4 órdenes con sus estados; el estado `clarificación` queda cubierto
por los unitarios.

---

## Criterio de cierre — cumplido
- [x] `config.py` con lista blanca (solo sandbox) y validación de rutas con `resolve()`.
- [x] `ejecutor.py` con las acciones del MVP; borrar solo vía gate; fuera de lista blanca / acción
      desconocida → rechazada sin ejecutar.
- [x] `log.py` append-only en `historial.jsonl` con todos los estados.
- [x] `cli.py` con el flujo completo y observabilidad conservada.
- [x] `test_ejecutor.py`: 30/30; sin regresiones en Fase 1 (12/12 + 13/13).
- [x] e2e real (a–c) verde; `historial.jsonl` como evidencia (e).
- [x] **Nada de Sesión 2** (delegación a Claude Code) implementado; sin voz/UI; lista blanca no ampliada.

## Archivos
- **Nuevos:** `router/config.py`, `router/ejecutor.py`, `router/log.py`, `benchmark/test_ejecutor.py`, `sandbox/`.
- **Modificados:** `router/cli.py` (flujo de ejecución + gate + log + pin v2), `README.md`.
- **No tocados** (prohibido): `schema.py`, `riesgo.py`, prompts del clasificador.

## Limitaciones vivas
1. `target`/`destination` se tratan como rutas relativas al sandbox (o alias de su raíz); no hay
   resolución semántica de descripciones en lenguaje natural. Suficiente para el MVP; mejora futura.
2. La acción `crear` ignora `destination` (siempre crea dentro del sandbox) — es un efecto de
   seguridad dado que el sandbox es el único directorio permitido; revisar al ampliar la lista blanca.
3. Heredadas de Fase 1: trampa #48 (solo GATEADA), anotación #18 pendiente.

## Reproducir
```bash
PY="C:/Users/gabri/AppData/Local/Programs/Python/Python312/python.exe"
"$PY" benchmark/test_ejecutor.py     # 30/30
"$PY" benchmark/test_riesgo.py       # 12/12 FN
"$PY" benchmark/test_trampa.py       # 13/13
# loop en vivo (ejecuta file_op reales dentro de sandbox/):
cd router && HO_PROMPT_VERSION=v2 "$PY" cli.py
```
