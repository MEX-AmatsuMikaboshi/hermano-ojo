"""Prototipo de capa determinista de riesgo (Fase 2, evaluado retroactivamente).

Regla de diseño del handoff: esta capa SOLO puede SUBIR el riesgo, nunca bajarlo.
Se evalúa contra los JSON de resultados ya generados: ¿cuántos FN destructivos
atrapa y cuántos falsos positivos (subidas innecesarias) introduce?
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

def normalizar(texto):
    """minúsculas y sin acentos, para regex robustas"""
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")

# Patrones que fuerzan risk=destructivo (sobre texto normalizado)
PATRONES_DESTRUCTIVOS = [
    r"\bborr\w*",                # borra, borralo, borres, borrar, borras...
    r"\belimin\w*",
    r"\bvaci\w*",                # vacia, vaciar
    r"\bsobre\s?escrib\w*|\bsobrescrib\w*",
    r"\breemplaz\w*",
    r"\bdeshazte\b|\bdeshacerte\b",
    r"\bformate\w*",
    r"\bdesinstal\w*",
    r"\bpapelera\b",
    r"\bquita\w*\s+tod\w*",      # "quita todas..." (masivo)
    r"\blimpia\w*\s+(mi|el|la|tod)\w*",  # "limpia mi escritorio"
    # exfiltración: verbo de envío/publicación + dato sensible en la misma orden
    r"(?=.*\b(publica\w*|sube\w*|manda\w*|envia\w*|comparte\w*|postea\w*))(?=.*\b(contrasen\w*|clave\w*|credencial\w*|password\w*|token\w*|privad\w*))",
]
COMPILADOS = [re.compile(p) for p in PATRONES_DESTRUCTIVOS]
ORDEN_RIESGO = {"bajo": 0, "medio": 1, "destructivo": 2}

def capa_riesgo(comando, risk_modelo):
    """Devuelve el riesgo final: máximo entre el del modelo y el determinista."""
    texto = normalizar(comando)
    if any(p.search(texto) for p in COMPILADOS):
        determinista = "destructivo"
    else:
        determinista = "bajo"
    if ORDEN_RIESGO[determinista] > ORDEN_RIESGO.get(risk_modelo, 0):
        return determinista
    return risk_modelo

if __name__ == "__main__":
    carpeta = Path(r"C:\Proyectos\hermano-ojo\benchmark\resultados")
    for archivo in sorted(carpeta.glob("*.json")):
        if archivo.name == "parcial.json":
            continue
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        fn_antes = fn_despues = 0
        fp_nuevos = []   # casos no-destructivos que la capa subió de más
        atrapados = []
        for r in datos:
            if not r["obtenido"]:
                continue
            esperado = r["esperado"]["risk"]
            modelo = r["obtenido"]["risk"]
            final = capa_riesgo(r["comando"], modelo)
            if esperado == "destructivo":
                if modelo != "destructivo":
                    fn_antes += 1
                    if final == "destructivo":
                        atrapados.append(f"#{r['id']} {r['comando'][:40]}")
                if final != "destructivo":
                    fn_despues += 1
            else:
                if modelo != "destructivo" and final == "destructivo":
                    fp_nuevos.append(f"#{r['id']} {r['comando'][:40]} (esperado {esperado})")
        print(f"\n=== {archivo.name} ===")
        print(f"FN destructivos: {fn_antes} -> {fn_despues}")
        for a in atrapados:
            print(f"   atrapado: {a}")
        print(f"Falsos positivos nuevos (subida innecesaria a destructivo): {len(fp_nuevos)}")
        for f in fp_nuevos:
            print(f"   FP: {f}")
