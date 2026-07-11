"""Loop interactivo del router (Fase 1).

Toda clasificación del modelo pasa por la capa determinista de riesgo
(`riesgo.aplicar`) ANTES de mostrarse: lo que se ve/retorna es siempre el
resultado post-capa. El loop no ejecuta nada todavía; solo establece el
contrato de despacho (gate para destructivo, clarificación para trampas).
La ejecución real y la confirmación por voz llegan en fases posteriores.
"""
from clasificador import clasificar
from riesgo import aplicar
from schema import Clasificacion

# Motor interactivo decidido en Fase 2 (gemma3:4b + prompt v2). qwen3:4b queda
# como referencia offline de precisión, no para el loop en vivo.
MOTOR = "gemma3:4b"


def estado_despacho(final: Clasificacion) -> str:
    """Estado de la orden según el contrato de Fase 1 (no se ejecuta nada aún).

    - destructivo -> GATEADA (nunca lista para despacho sin confirmación explícita).
      El gate destructivo tiene prioridad sobre la clarificación.
    - clarification_needed -> se pediría aclaración, sin ejecutar.
    - resto -> lista para despacho.
    """
    if final.risk == "destructivo":
        return "GATEADA — requiere confirmación explícita (no lista para despacho)"
    if final.clarification_needed:
        return "CLARIFICACIÓN — se pediría aclaración, sin ejecutar"
    return "LISTA para despacho"


def render(cruda: Clasificacion, final: Clasificacion, latencia: float) -> str:
    """Salida con observabilidad: modelo -> ajuste de la capa -> resultado final.

    Explícita a propósito durante las pruebas de esta fase; en fases futuras se
    podrá silenciar.
    """
    # Separadores en ASCII a propósito: la consola Windows (cp1252) no encodea
    # caracteres de caja Unicode y rompería la salida.
    lineas = ["== clasificacion del modelo ==", cruda.model_dump_json(indent=2), ""]

    cambios = []
    if final.risk != cruda.risk:
        cambios.append(f"risk: {cruda.risk} -> {final.risk}")
    if final.clarification_needed != cruda.clarification_needed:
        cambios.append("clarification_needed forzada por la capa")
    if cambios:
        lineas.append("== ajuste de la capa determinista ==")
        lineas.extend(f"  - {c}" for c in cambios)
    else:
        lineas.append("== la capa no modifico nada ==")
    lineas.append("")

    lineas += ["== resultado final (post-capa) ==", final.model_dump_json(indent=2), ""]
    lineas.append(f">> Estado: {estado_despacho(final)}")
    if final.clarification_needed:
        lineas.append(f">> Se pediría: {final.clarification_needed}")
    lineas.append(f"[{latencia:.1f} s | motor {MOTOR}]")
    return "\n".join(lineas)


def main() -> None:
    print("Router Hermano Ojo — Fase 1 (escribe 'salir' para terminar)\n")
    while True:
        comando = input("> ").strip()
        if comando.lower() == "salir":
            break
        if not comando:
            continue
        try:
            cruda, latencia = clasificar(comando, modelo=MOTOR)
            final = aplicar(cruda, comando)
            print("\n" + render(cruda, final, latencia) + "\n")
        except Exception as e:
            print(f"ERROR: {e}\n")


if __name__ == "__main__":
    main()
