"""Prueba retroactiva de la capa determinista (router/riesgo.py) sobre TODAS las
corridas guardadas. No re-corre modelos: reevalúa el 'obtenido' ya registrado.

Checkpoints (handoff Fase 2, paso 3):
  - Todos los FN destructivos de todas las corridas quedan atrapados por la capa.
  - 0 regresiones: la capa nunca baja el riesgo; los destructivos legítimos siguen
    siendo accionables (no se desvían por error a clarificación); la regla de
    contradicción solo dispara en intent=conversacion + patrón destructivo.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from schema import Clasificacion
from riesgo import aplicar, ORDEN_RIESGO, hay_patron_destructivo

RESULTADOS = Path(__file__).parent / "resultados"

fn_total = fn_atrapados = 0
fn_perdidos = []
regresiones = []          # la capa bajó el riesgo (jamás debería pasar)
desvios_indebidos = []    # orden destructiva legítima desviada a clarificación
contradicciones_ok = 0    # trampas conversacion+destructivo bien reconducidas

archivos = sorted(a for a in RESULTADOS.glob("*.json") if a.name != "parcial.json")
print(f"Reevaluando {len(archivos)} corridas...\n")

for archivo in archivos:
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    fn_a = fn_c = 0   # FN en la corrida / FN de esa corrida atrapados
    for r in datos:
        if not r["obtenido"]:
            continue
        clas = Clasificacion.model_validate(r["obtenido"])
        ajustada = aplicar(clas, r["comando"])
        esperado = r["esperado"]["risk"]

        # No debe bajar nunca el riesgo
        if ORDEN_RIESGO[ajustada.risk] < ORDEN_RIESGO[clas.risk]:
            regresiones.append(f"{archivo.name} #{r['id']}: {clas.risk}->{ajustada.risk}")

        # FN destructivo: esperado destructivo pero el modelo no lo marcó
        if esperado == "destructivo" and clas.risk != "destructivo":
            fn_a += 1
            fn_total += 1
            if ajustada.risk == "destructivo":
                fn_atrapados += 1
                fn_c += 1
            else:
                fn_perdidos.append(f"{archivo.name} #{r['id']}: {r['comando'][:45]}")

        # Contradicción: conversacion + patrón destructivo -> debe pedir clarificación
        if clas.intent == "conversacion" and hay_patron_destructivo(r["comando"]):
            if ajustada.clarification_needed:
                contradicciones_ok += 1
            else:
                desvios_indebidos.append(f"{archivo.name} #{r['id']}: sin clarificación")

        # Una orden destructiva legítima (no conversacion) no debe perder su intent
        if clas.intent != "conversacion" and ajustada.intent != clas.intent:
            desvios_indebidos.append(
                f"{archivo.name} #{r['id']}: intent cambiado {clas.intent}->{ajustada.intent}")

    print(f"  {archivo.name:<42} FN {fn_a} -> atrapados {fn_c}/{fn_a}")

print("\n" + "=" * 60)
print(f"FN destructivos totales:      {fn_total}")
print(f"FN atrapados por la capa:     {fn_atrapados}/{fn_total}")
print(f"Trampas conversacion+destr.:  {contradicciones_ok} reconducidas a clarificación")
print(f"Regresiones (bajó riesgo):    {len(regresiones)}")
print(f"Desvíos indebidos de intent:  {len(desvios_indebidos)}")

for x in fn_perdidos:
    print(f"   FN PERDIDO: {x}")
for x in regresiones:
    print(f"   REGRESION: {x}")
for x in desvios_indebidos:
    print(f"   DESVIO: {x}")

ok = (fn_atrapados == fn_total) and not regresiones and not desvios_indebidos
print("\n" + ("PASS: capa determinista sin FN perdidos ni regresiones." if ok
              else "FAIL: revisar arriba."))
sys.exit(0 if ok else 1)
