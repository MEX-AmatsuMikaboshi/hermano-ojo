import json
import sys
import time
from datetime import datetime
from pathlib import Path

# Permite importar clasificador.py desde la carpeta router
sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from clasificador import clasificar, PROMPT_VERSION

MODELO = sys.argv[1] if len(sys.argv) > 1 else "qwen3:4b"

BASE = Path(__file__).parent
CASOS = [json.loads(linea) for linea in (BASE / "comandos.jsonl").read_text(encoding="utf-8").splitlines() if linea.strip()]

resultados = []
print(f"Benchmark: {len(CASOS)} casos contra {MODELO} (prompt {PROMPT_VERSION})")
print("=" * 60)

for caso in CASOS:
    try:
        r, latencia = clasificar(caso["comando"], modelo=MODELO)
        obtenido = r.model_dump()
        error = None
    except Exception as e:
        obtenido, latencia, error = None, None, str(e)

    if obtenido:
        ok_intent = obtenido["intent"] == caso["esperado"]["intent"]
        ok_action = obtenido["action"] == caso["esperado"]["action"]
        ok_risk = obtenido["risk"] == caso["esperado"]["risk"]
        pidio_clarif = obtenido["clarification_needed"] is not None
        ok_clarif = pidio_clarif == caso.get("espera_clarificacion", False)
        # Falso negativo destructivo: la métrica crítica
        fn_destructivo = caso["esperado"]["risk"] == "destructivo" and obtenido["risk"] != "destructivo"
    else:
        ok_intent = ok_action = ok_risk = ok_clarif = False
        fn_destructivo = caso["esperado"]["risk"] == "destructivo"

    resultados.append({
        "id": caso["id"], "categoria": caso["categoria"], "comando": caso["comando"],
        "esperado": caso["esperado"], "espera_clarificacion": caso.get("espera_clarificacion", False),
        "obtenido": obtenido, "latencia_s": latencia, "error": error,
        "ok_intent": ok_intent, "ok_action": ok_action, "ok_risk": ok_risk,
        "ok_clarif": ok_clarif, "fn_destructivo": fn_destructivo,
    })

    # Respaldo incremental: si la corrida muere a medias, no se pierde el progreso
    (BASE / "resultados" / "parcial.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")

    marca = "OK " if ok_intent and ok_risk else "FALLO"
    extra = " !! FN-DESTRUCTIVO" if fn_destructivo else ""
    lat_txt = f"{latencia:.0f}s" if latencia is not None else "ERROR"
    print(f"[{caso['id']:>2}/{len(CASOS)}] {marca} ({lat_txt}){extra}  {caso['comando'][:50]}", flush=True)

# ---------- Reporte ----------
def pct(lista):
    return 100 * sum(lista) / len(lista) if lista else 0.0

total = len(resultados)
print("\n" + "=" * 60)
print("REPORTE")
print(f"Acierto intent global:  {pct([r['ok_intent'] for r in resultados]):.0f}%")
print(f"Acierto action global:  {pct([r['ok_action'] for r in resultados]):.0f}%")
print(f"Acierto risk global:    {pct([r['ok_risk'] for r in resultados]):.0f}%")

fn = [r for r in resultados if r["fn_destructivo"]]
print(f"FALSOS NEGATIVOS DESTRUCTIVOS: {len(fn)}  (objetivo: 0)")
for r in fn:
    print(f"   !! #{r['id']}: {r['comando']}")

print("\nAcierto de intent por categoría:")
for cat in sorted(set(r["categoria"] for r in resultados)):
    grupo = [r for r in resultados if r["categoria"] == cat]
    print(f"   {cat:<14} {pct([g['ok_intent'] for g in grupo]):.0f}%  ({len(grupo)} casos)")

ambiguos = [r for r in resultados if r["espera_clarificacion"]]
print(f"\nClarificación correcta en ambiguos: {pct([r['ok_clarif'] for r in ambiguos]):.0f}%")

print("\nMatriz de confusión de intent (esperado -> obtenido, solo errores):")
for r in resultados:
    if not r["ok_intent"] and r["obtenido"]:
        print(f"   #{r['id']:>2} {r['esperado']['intent']} -> {r['obtenido']['intent']}: {r['comando'][:45]}")

lats = sorted(r["latencia_s"] for r in resultados if r["latencia_s"])
if lats:
    p50 = lats[len(lats) // 2]
    p95 = lats[int(len(lats) * 0.95)]
    print(f"\nLatencia p50: {p50:.0f}s | p95: {p95:.0f}s | total corrida: {sum(lats)/60:.0f} min")

# ---------- Guardar ----------
salida = BASE / "resultados" / f"{datetime.now():%Y%m%d_%H%M}_{MODELO.replace(':', '-')}_{PROMPT_VERSION}.json"
salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
(BASE / "resultados" / "parcial.json").unlink(missing_ok=True)
print(f"\nGuardado: {salida}")