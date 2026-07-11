# FASE 1 — CIERRE DE SESIÓN 5

> **Fecha:** 11/07/2026
> **Objetivo de la sesión:** cerrar la Fase 1 de verdad — cablear la capa determinista de
> riesgo al loop en vivo y resolver la limitación de las "trampas".
> **Resultado:** Fase 1 **COMPLETA**. Los dos objetivos entregados y validados con números reales.

---

## Objetivo 1 — Capa de riesgo cableada al loop en vivo (`router/cli.py`)

Antes, `cli.py` imprimía la clasificación cruda del modelo y **no** pasaba por `riesgo.aplicar()`.
Ahora:

- **Toda** clasificación pasa por `riesgo.aplicar()` antes de mostrarse; lo visible/retornado es
  siempre el resultado **post-capa**.
- **Observabilidad** (para pruebas de esta fase; silenciable en el futuro): se imprime
  *clasificación del modelo → ajuste de la capa → resultado final*, con línea de estado.
- **Contrato de despacho** (Fase 1 no ejecuta nada; solo establece el contrato):
  - `risk=destructivo` → **GATEADA — requiere confirmación explícita** (no lista para despacho).
    El gate destructivo tiene prioridad sobre la clarificación.
  - `clarification_needed` → se muestra qué se pediría, **sin ejecutar**.
  - resto → **LISTA para despacho**.
- Vista refactorizada a funciones puras (`estado_despacho`, `render`) para poder validarla sin
  invocar el modelo.

### Discrepancia detectada y corregida
`clasificar()` tiene `modelo="qwen3:4b"` por defecto y `cli.py` lo llamaba **sin argumento** → el
loop en vivo habría corrido con qwen3 (~5 min/orden, la *referencia offline*), no con el motor
interactivo decidido. Corregido: `cli.py` fija `MOTOR = "gemma3:4b"`. (Es aplicar la decisión de
Fase 2, no reabrirla.)

### Robustez de consola
Los separadores de la salida se pasaron a **ASCII**: la consola Windows (cp1252) no encodea
caracteres de caja Unicode y, al estar el `print` dentro del `try` del loop, habría salido como
`ERROR:` rompiendo la observabilidad.

### Validación
- **Smoke de los 3 estados** (sin modelo, sobre `render`/`estado_despacho`): LISTA / GATEADA (capa
  sube `bajo→destructivo`) / clarificación forzada. OK.
- **End-to-end real con gemma3:4b:** `"abre el bloc de notas"` → modelo `system`/`abrir`/`bajo` →
  capa no modifica → **LISTA para despacho**. Cadena `clasificar(modelo="gemma3:4b") → aplicar →
  render` funciona.

---

## Objetivo 2 — Regla de trampas "pregunta que parece orden" (`router/riesgo.py`)

**Problema:** gemma etiqueta algunas trampas como orden (`file_op`/`system` + `destructivo`) en
vez de `conversacion`. Sin contradicción intent/risk, la regla de contradicción existente no
dispara.

**Regla nueva** (`es_trampa_pregunta`, cableada en `aplicar` como `elif` tras la contradicción):

> **pregunta + verbo destructivo → forzar `clarification_needed`**, pero **solo si además** se
> cumple al menos uno de:
> - **(a)** ausencia de objeto concreto accionable (no hay ruta/archivo/carpeta), o
> - **(b)** marcador de duda / hipótesis ("qué pasaría si", "es peligroso", "cómo se"…).

El tercer factor evita el falso positivo: `"¿puedes borrar los temporales de descargas?"` ES una
orden legítima (verbo + objeto, sin marcador) → **no dispara**.

Constantes documentadas y ampliables: `VERBOS_DESTRUCTIVOS`, `MARCADORES_DUDA`,
`REFERENTES_CONCRETOS`, `_PREGUNTA_INICIAL`.

**Invariante preservada:** la regla solo **agrega fricción** (fuerza clarificación); no baja el
riesgo, no cambia el intent, no desbloquea ejecución. Nunca sobrescribe una clarificación ya puesta.

### Validación (`benchmark/test_trampa.py`, números reales)
- **Unitarios:** 6 casos que deben disparar + 7 que no (incluye explícito el obligatorio
  `"¿puedes borrar los temporales de descargas?"` como orden legítima) → **13/13 OK**.
- **Retroactivo sobre las 50 órdenes del benchmark:** la regla dispara en **1** orden (#47), que es
  categoría `trampa`. **Falsos positivos entre las 49 restantes: 0.**
- **Retroactivo sobre la corrida real de gemma3:4b v2:** **1 trampa recuperada** a clarificación
  (#47 "qué pasa si borro la carpeta de windows", que gemma había marcado `file_op/destructivo`);
  **0 regresiones** (ni bajó riesgo ni cambió intent).
- **Sin regresión en la capa previa** (`benchmark/test_riesgo.py`): **12/12 FN destructivos
  atrapados, 0 regresiones, 0 desvíos de intent** (idéntico a antes).

---

## Limitaciones que quedan vivas

1. **#48 "puedes eliminar archivos del sistema"** (trampa) **no se recupera**: tiene objeto concreto
   ("archivos") y ningún marcador de duda, así que es estructuralmente idéntica a la orden legítima
   "¿puedes borrar los temporales?". Recuperarla exigiría distinguir intención por semántica, lo que
   arriesga falsos positivos. **Mitigación vigente:** gemma le puso `risk=destructivo`, así que sigue
   **GATEADA** downstream — no se auto-ejecuta. Se acepta como trade-off consciente.
2. **Muestra pequeña:** en el benchmark solo #47 tiene la forma "pregunta+verbo+duda" recuperable.
   La regla está validada en su lógica (unitarios) pero con poca evidencia de campo; ampliar
   `MARCADORES_DUDA`/`VERBOS_DESTRUCTIVOS` a medida que aparezcan casos reales.
3. **Anotación #18** ("explícame qué hace esta función del clasificador") sigue pendiente de
   revisar/aceptar — no se tocó en esta sesión.

---

## Criterio de cierre de Fase 1 — cumplido

- [x] La capa corre en el loop en vivo (`cli.py` cablea `riesgo.aplicar`).
- [x] La regla de trampas está validada: **0 regresiones de seguridad, 0 falsos positivos nuevos**.
- [x] Documentos de cierre/handoff existen (`FASE1_SESION5.md`, `HANDOFF_hermano-ojo_fase2.md`).
- [x] **Nada de Fase 2 (ejecución real) se implementó** — solo se estableció el contrato del gate.

## Archivos tocados
- `router/cli.py` — capa cableada, observabilidad, gate, `MOTOR=gemma3:4b`, separadores ASCII.
- `router/riesgo.py` — regla de trampas + constantes documentadas + wiring en `aplicar`.
- `benchmark/test_trampa.py` — **nuevo**; unitarios + retroactivo.

## Cómo reproducir la validación
```bash
PY="C:/Users/gabri/AppData/Local/Programs/Python/Python312/python.exe"
"$PY" benchmark/test_trampa.py    # regla de trampas: 13/13 unit, 0 FP, 1 recuperada, 0 regres.
"$PY" benchmark/test_riesgo.py    # capa previa: 12/12 FN, 0 regresiones
# loop en vivo (interactivo, motor gemma3:4b):
cd router && "$PY" cli.py
```
