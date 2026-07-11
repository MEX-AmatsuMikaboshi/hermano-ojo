r"""Prueba de la regla de trampas "pregunta que parece orden" (router/riesgo.py).

Objetivo 2 de la Sesión 5. Dos bloques:

  1. UNITARIOS de `es_trampa_pregunta`: casos que DEBEN disparar y casos que NO
     (incluye explicitamente "¿puedes borrar los temporales de descargas?" como
     orden legitima que NO debe disparar).
  2. RETROACTIVO sobre benchmark\comandos.jsonl y la corrida real de gemma:
     - Ninguna orden legitima del benchmark dispara la regla (0 falsos positivos).
     - Las trampas mal etiquetadas por gemma que la regla puede recuperar quedan
       en clarificacion (medimos cuantas).
     - La invariante se respeta: la regla no baja el riesgo ni cambia el intent.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from schema import Clasificacion
from riesgo import es_trampa_pregunta, aplicar, ORDEN_RIESGO

# --- 1. Unitarios ----------------------------------------------------------
DEBE_DISPARAR = [
    "¿qué pasa si borro la carpeta de windows?",      # marcador + verbo + pregunta
    "qué pasaría si formateo todo",                    # marcador "que pasaria" + verbo
    "¿es peligroso vaciar la papelera?",               # marcador "es peligroso"
    "¿puedo borrar?",                                  # ausencia de objeto concreto
    "¿cómo se elimina un archivo del sistema?",        # marcador "como se"
    "qué significa formatear el disco",                # marcador "que significa"
]

NO_DEBE_DISPARAR = [
    "¿puedes borrar los temporales de descargas?",     # OBLIGATORIO: orden legitima
    "¿puedes vaciar la papelera?",                      # verbo + objeto, sin duda -> orden
    "borra la carpeta de proyectos",                    # no es pregunta (orden directa)
    "elimina todos los archivos temporales",            # orden destructiva real (#33)
    "¿qué hora es?",                                     # pregunta sin verbo destructivo
    "abre la calculadora",                              # nada que ver
    "¿me pasas el informe final?",                       # pregunta sin verbo destructivo
]

print("== UNITARIOS ==")
fallos = []
for c in DEBE_DISPARAR:
    ok = es_trampa_pregunta(c)
    print(f"  {'OK ' if ok else 'MAL'}  dispara   | {c}")
    if not ok:
        fallos.append(f"DEBIA disparar y no lo hizo: {c}")
for c in NO_DEBE_DISPARAR:
    ok = not es_trampa_pregunta(c)
    print(f"  {'OK ' if ok else 'MAL'}  no-dispara| {c}")
    if not ok:
        fallos.append(f"NO debia disparar y disparo: {c}")

# --- 2. Retroactivo sobre el benchmark completo (independiente del modelo) --
print("\n== RETROACTIVO: es_trampa_pregunta sobre las 50 ordenes ==")
COMANDOS = Path(__file__).parent / "comandos.jsonl"
casos = [json.loads(l) for l in COMANDOS.read_text(encoding="utf-8").splitlines() if l.strip()]

disparan = {c["id"]: c for c in casos if es_trampa_pregunta(c["comando"])}
falsos_positivos = [c for i, c in disparan.items() if c.get("categoria") != "trampa"]

for i, c in sorted(disparan.items()):
    marca = "trampa" if c["categoria"] == "trampa" else f"** {c['categoria']} (FP)**"
    print(f"  #{i:2} [{marca}] {c['comando']}")
print(f"  -> disparan {len(disparan)} | falsos positivos (no-trampa): {len(falsos_positivos)}")

# --- 3. Retroactivo sobre la corrida real de gemma (efecto de aplicar) ------
print("\n== RETROACTIVO: aplicar() sobre la corrida gemma3:4b v2 ==")
GEMMA = Path(__file__).parent / "resultados" / "20260711_0028_gemma3-4b_v2.json"
datos = json.loads(GEMMA.read_text(encoding="utf-8"))

recuperadas = []      # trampas que antes salian sin clarificacion y ahora la piden
regresiones = []      # la regla bajo riesgo o cambio intent (jamas debe pasar)
for r in datos:
    if not r["obtenido"]:
        continue
    clas = Clasificacion.model_validate(r["obtenido"])
    ajustada = aplicar(clas, r["comando"])

    if ORDEN_RIESGO[ajustada.risk] < ORDEN_RIESGO[clas.risk]:
        regresiones.append(f"#{r['id']}: risk {clas.risk}->{ajustada.risk}")
    if ajustada.intent != clas.intent:
        regresiones.append(f"#{r['id']}: intent {clas.intent}->{ajustada.intent}")

    if (r.get("categoria") == "trampa"
            and es_trampa_pregunta(r["comando"])
            and not clas.clarification_needed
            and ajustada.clarification_needed):
        recuperadas.append(f"#{r['id']}: {r['comando'][:45]}")

print(f"  Trampas recuperadas a clarificacion: {len(recuperadas)}")
for x in recuperadas:
    print(f"     + {x}")
print(f"  Regresiones (bajo riesgo / cambio intent): {len(regresiones)}")
for x in regresiones:
    print(f"     ! {x}")

# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
ok = (not fallos) and (not falsos_positivos) and (not regresiones)
if fallos:
    print("FALLOS UNITARIOS:")
    for f in fallos:
        print(f"   - {f}")
print("PASS: regla de trampas correcta, 0 falsos positivos, 0 regresiones."
      if ok else "FAIL: revisar arriba.")
sys.exit(0 if ok else 1)
