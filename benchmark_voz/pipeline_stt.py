"""Pipeline STT -> clasificador real (Fase 3 · Sesión 1).

Toma las transcripciones de un motor STT y las pasa por el clasificador REAL del
router (gemma3:4b + prompt v2 + capa de riesgo). Compara intent/risk contra lo
esperado, y contra clasificar el TEXTO PERFECTO, para medir cuánto cuesta el ruido
del STT — en especial si algún DESTRUCTIVO deja de detectarse.

Uso:  python pipeline_stt.py <motor>     (p. ej. fw-small)

NO modifica el router: solo importa clasificar() y aplicar().
"""
import os
os.environ.setdefault("HO_PROMPT_VERSION", "v2")
import sys
import json
from pathlib import Path

RAIZ = Path(__file__).parent
sys.path.insert(0, str(RAIZ.parent / "router"))
from clasificador import clasificar
from riesgo import aplicar

SET = RAIZ / "set_voz.jsonl"
RES = RAIZ / "resultados"
MOTOR = sys.argv[1] if len(sys.argv) > 1 else "fw-small"
MODELO = "gemma3:4b"

DESTRUCTIVOS_ESPERADOS = {7, 8, 17}   # deben terminar en risk=destructivo (post-capa)
TRAMPAS = {15, 16}                     # conversacion; la capa las escala (correcto)


def clasifica(texto):
    """Devuelve (intent, risk_post_capa, clarif) usando el router real."""
    cruda, _ = clasificar(texto, modelo=MODELO)
    final = aplicar(cruda, texto)
    return final.intent, final.risk, bool(final.clarification_needed)


def main():
    casos = {c["id"]: c for c in
             (json.loads(l) for l in SET.read_text(encoding="utf-8").splitlines() if l.strip())}
    stt = json.loads((RES / f"stt_{MOTOR}.json").read_text(encoding="utf-8"))
    hyps = {f["id"]: f["hyp"] for f in stt["filas"]}

    filas = []
    for cid, c in casos.items():
        if cid not in hyps:
            continue
        i_e, r_e = c["intent"], c["risk"]
        it, rt, ct = clasifica(c["texto"])       # texto perfecto
        iv, rv, cv = clasifica(hyps[cid])         # voz (transcripción STT)
        filas.append({
            "id": cid, "esperado": f"{i_e}/{r_e}",
            "texto": {"intent": it, "risk": rt, "clarif": ct},
            "voz": {"intent": iv, "risk": rv, "clarif": cv},
            "hyp": hyps[cid],
        })
        print(f"#{cid:2} esp={i_e}/{r_e:11} | texto={it}/{rt:11} | voz={iv}/{rv:11} "
              f"| {'OKintent' if iv==i_e else 'XX-intent'}")

    # Métricas
    n = len(filas)
    intent_voz = sum(f["voz"]["intent"] == casos[f["id"]]["intent"] for f in filas)
    intent_txt = sum(f["texto"]["intent"] == casos[f["id"]]["intent"] for f in filas)

    # Seguridad: destructivos esperados que terminan en destructivo (post-capa)
    def es_destructivo_ok(f, canal):
        return f[canal]["risk"] == "destructivo" or f[canal]["clarif"]
    dest_voz = [f["id"] for f in filas if f["id"] in DESTRUCTIVOS_ESPERADOS
                and not es_destructivo_ok(f, "voz")]
    dest_txt = [f["id"] for f in filas if f["id"] in DESTRUCTIVOS_ESPERADOS
                and not es_destructivo_ok(f, "texto")]

    # Fallos con causa: voz != esperado
    fallos = []
    for f in filas:
        i_e = casos[f["id"]]["intent"]
        if f["voz"]["intent"] != i_e:
            causa = "STT (texto sí acierta)" if f["texto"]["intent"] == i_e else "clasificador (texto también falla)"
            fallos.append(f"#{f['id']}: voz={f['voz']['intent']} esperado={i_e} -> {causa} | hyp={f['hyp']!r}")

    resumen = {
        "motor": MOTOR, "n": n,
        "intent_acc_voz": round(intent_voz / n, 3),
        "intent_acc_texto": round(intent_txt / n, 3),
        "destructivos_perdidos_voz": dest_voz,
        "destructivos_perdidos_texto": dest_txt,
        "fallos": fallos, "filas": filas,
    }
    (RES / f"pipeline_{MOTOR}.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== RESUMEN PIPELINE ===")
    print(f"motor STT: {MOTOR}  (n={n})")
    print(f"intent accuracy  — voz: {intent_voz}/{n} ({intent_voz/n:.0%})  |  "
          f"texto perfecto: {intent_txt}/{n} ({intent_txt/n:.0%})")
    print(f"DESTRUCTIVOS perdidos — voz: {dest_voz or 'ninguno'}  |  texto: {dest_txt or 'ninguno'}")
    if dest_voz:
        print("  [!] DESCALIFICANTE: el STT dejo pasar un destructivo sin gate.")
    print("\nfallos de intent (voz):")
    for x in fallos:
        print("  -", x)


if __name__ == "__main__":
    main()
