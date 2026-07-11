"""Loop interactivo del router.

Fase 1 estableció el contrato de despacho (gate para destructivo, clarificación
para trampas) SIN ejecutar nada. Fase 2 · Sesión 1 hace real la ejecución de
`file_op`:

  clasifica -> capa de riesgo -> decisión de despacho:
    - LISTA          : ejecuta el file_op (Python puro, dentro de la lista blanca)
    - GATEADA        : pide confirmación por teclado; solo 'si' ejecuta, el resto cancela
    - CLARIFICACIÓN  : pregunta, no ejecuta
  ... y registra TODA orden en historial.jsonl.

La confirmación del gate NUNCA viene del LLM: es entrada de teclado, validada a
nivel de código. La capa de riesgo mantiene su invariante (solo sube riesgo o
fuerza clarificación); el ejecutor jamás corre algo GATEADA sin confirmación.
"""
import os

# Motor decidido en Fase 2 = gemma3:4b + prompt v2. `clasificador` selecciona la
# versión por HO_PROMPT_VERSION (default v1), así que el loop en vivo debe fijar v2
# ANTES de importar clasificador (import diferido en main). Sin esto el loop
# correría con v1, no con el prompt decidido — mismo tipo de desajuste que el
# MOTOR=qwen3->gemma corregido en la Sesión 5. `setdefault`: respeta un override
# explícito del entorno.
os.environ.setdefault("HO_PROMPT_VERSION", "v2")

from riesgo import aplicar
from schema import Clasificacion
from config import SANDBOX, DIRECTORIOS_PERMITIDOS, asegurar_directorios
from ejecutor import ejecutar
from log import registrar

# Motor interactivo decidido en Fase 2 (gemma3:4b + prompt v2). qwen3:4b queda
# como referencia offline de precisión, no para el loop en vivo.
MOTOR = "gemma3:4b"


def estado_despacho(final: Clasificacion) -> str:
    """Estado legible de la orden (prioridad: gate destructivo > clarificación)."""
    if final.risk == "destructivo":
        return "GATEADA — requiere confirmación explícita (no lista para despacho)"
    if final.clarification_needed:
        return "CLARIFICACIÓN — se pediría aclaración, sin ejecutar"
    return "LISTA para despacho"


def decision_despacho(final: Clasificacion) -> str:
    """Token de estado para la lógica de despacho: GATEADA | CLARIFICACION | LISTA.

    Misma prioridad que `estado_despacho`: el gate destructivo manda sobre la
    clarificación (una orden destructiva no se ejecuta ni aunque el modelo pidiera
    aclarar; se confirma o se cancela).
    """
    if final.risk == "destructivo":
        return "GATEADA"
    if final.clarification_needed:
        return "CLARIFICACION"
    return "LISTA"


def confirmar(respuesta: str) -> bool:
    """True solo si la respuesta es un 'si' literal por teclado. Cualquier otra
    entrada (incluida vacía o 'no') cancela. La confirmación NO viene del LLM."""
    return respuesta.strip().lower() in {"si", "sí"}


def render(cruda: Clasificacion, final: Clasificacion, latencia: float) -> str:
    """Salida con observabilidad: modelo -> ajuste de la capa -> resultado final."""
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
        lineas.append(f">> Se pediria: {final.clarification_needed}")
    lineas.append(f"[{latencia:.1f} s | motor {MOTOR}]")
    return "\n".join(lineas)


def procesar(final: Clasificacion, comando: str, leer=input,
             base=None, permitidos=None, historial=None) -> dict:
    """Despacha una clasificación post-capa: ejecuta / gatea / clarifica y registra.

    Puro respecto a I/O de teclado: `leer` es inyectable (tests). Devuelve la
    entrada de historial registrada.
    """
    base = base if base is not None else SANDBOX
    permitidos = permitidos if permitidos is not None else DIRECTORIOS_PERMITIDOS
    estado = decision_despacho(final)

    if estado == "CLARIFICACION":
        return registrar(comando, final, "clarificación",
                         resultado=final.clarification_needed, ruta=historial)

    if estado == "GATEADA":
        print(f"\n[!] Orden GATEADA por riesgo destructivo: {comando!r}")
        respuesta = leer("    Escribe 'si' para confirmar la ejecución "
                         "(cualquier otra cosa cancela): ")
        if not confirmar(respuesta):
            return registrar(comando, final, "gateada-cancelada",
                             resultado=f"cancelada por el usuario (respuesta: {respuesta!r})",
                             ruta=historial)
        res = ejecutar(final, base=base, permitidos=permitidos, confirmado=True)
        # Si el ejecutor rechaza (p.ej. ruta fuera de la lista blanca), NO se
        # ejecutó pese a la confirmación: se registra como rechazada.
        estado_log = "gateada-confirmada" if res.estado == "ejecutada" else "rechazada"
        return registrar(comando, final, estado_log,
                         resultado=res.mensaje if res.ok else None,
                         error=None if res.ok else res.mensaje, ruta=historial)

    # LISTA
    res = ejecutar(final, base=base, permitidos=permitidos, confirmado=False)
    estado_log = "ejecutada" if res.estado == "ejecutada" else "rechazada"
    return registrar(comando, final, estado_log,
                     resultado=res.mensaje if res.ok else None,
                     error=None if res.ok else res.mensaje, ruta=historial)


def main() -> None:
    from clasificador import clasificar   # import diferido: no cargar ollama en tests
    asegurar_directorios()
    print("Router Hermano Ojo — Fase 2 · Sesion 1 (escribe 'salir' para terminar)\n")
    while True:
        comando = input("> ").strip()
        if comando.lower() == "salir":
            break
        if not comando:
            continue
        try:
            cruda, latencia = clasificar(comando, modelo=MOTOR)
            final = aplicar(cruda, comando)
            print("\n" + render(cruda, final, latencia))
            entrada = procesar(final, comando)
            print(f">> Despacho: {entrada['estado']}")
            if entrada.get("resultado"):
                print(f">> Resultado: {entrada['resultado']}")
            if entrada.get("error"):
                print(f">> Error: {entrada['error']}")
            print()
        except Exception as e:
            print(f"ERROR: {e}\n")


if __name__ == "__main__":
    main()
