"""Loop interactivo del router.

Flujo completo (Fase 2 · Sesión 2):

  clasifica -> capa de riesgo -> decisión de despacho:
    - LISTA          : ejecuta según intent
                         · file_op     -> ejecutor local (Python puro, lista blanca)
                         · claude_code -> delega al Agent SDK (cwd=sandbox, permisos acotados)
    - GATEADA        : pide confirmación por teclado; solo 'si' ejecuta/delega, el resto cancela
    - CLARIFICACIÓN  : un solo ciclo de repregunta -> re-clasifica el texto enriquecido desde
                       cero; si vuelve a pedir aclaración, aborta (clarificación-sin-resolver)
  ... y registra TODA orden (y el ciclo de clarificación) en historial.jsonl.

La confirmación del gate NUNCA viene del LLM: es entrada de teclado, validada en código.
La capa de riesgo mantiene su invariante (solo sube riesgo o fuerza clarificación); ni el
ejecutor ni el delegado corren algo GATEADA sin confirmación.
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
from sistema import ejecutar_system
from delegado import delegar as _delegar_default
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


def _merge(a, b):
    """Fusiona dos dicts opcionales en uno (o None si ambos vacíos)."""
    if not a and not b:
        return None
    return {**(a or {}), **(b or {})}


def _ejecutar_o_delegar(final, comando, base, permitidos, confirmado,
                        delegar_fn, estado_exito_fileop):
    """Corre la acción real según intent y devuelve (estado_log, resultado, error, extra).

    - claude_code -> delega al Agent SDK; estado = delegada-ejecutada/delegada-error
      (independiente del contexto de gate: la delegación ya corrió).
    - file_op     -> ejecutor local; estado = `estado_exito_fileop` o 'rechazada'.
    - system      -> ejecutor system (abrir apps); 'no-soportada' si la acción no
      es abrir; nunca delega.
    - otro intent -> rechazada (no ejecutable en esta sesión).
    """
    if final.intent == "claude_code":
        rd = delegar_fn(comando, cwd=base, permitidos=permitidos)
        return (rd.estado,
                rd.resumen if rd.ok else None,
                None if rd.ok else rd.resumen,
                {"delegado": rd.detalles})
    if final.intent == "file_op":
        res = ejecutar(final, base=base, permitidos=permitidos, confirmado=confirmado)
        estado = estado_exito_fileop if res.estado == "ejecutada" else "rechazada"
        return (estado,
                res.mensaje if res.ok else None,
                None if res.ok else res.mensaje,
                None)
    if final.intent == "system":
        res = ejecutar_system(final)
        if res.estado == "no-soportada":
            return ("no-soportada", None, res.mensaje, None)
        estado = estado_exito_fileop if res.estado == "ejecutada" else "rechazada"
        return (estado,
                res.mensaje if res.ok else None,
                None if res.ok else res.mensaje,
                None)
    return ("rechazada", None,
            f"Intent '{final.intent}' no ejecutable en esta sesión.", None)


def procesar(final: Clasificacion, comando: str, leer=input,
             base=None, permitidos=None, historial=None,
             delegar_fn=None, extra=None) -> dict:
    """Despacha una clasificación post-capa: ejecuta/delega/gatea/clarifica y registra.

    Puro respecto a I/O de teclado y red: `leer` y `delegar_fn` son inyectables (tests).
    `extra` se fusiona en la entrada de log (contexto de clarificación). Devuelve la
    entrada de historial registrada.
    """
    base = base if base is not None else SANDBOX
    permitidos = permitidos if permitidos is not None else DIRECTORIOS_PERMITIDOS
    delegar_fn = delegar_fn if delegar_fn is not None else _delegar_default
    estado = decision_despacho(final)

    if estado == "CLARIFICACION":
        return registrar(comando, final, "clarificación",
                         resultado=final.clarification_needed, ruta=historial, extra=extra)

    if estado == "GATEADA":
        print(f"\n[!] Orden GATEADA por riesgo destructivo: {comando!r}")
        respuesta = leer("    Escribe 'si' para confirmar la ejecución "
                         "(cualquier otra cosa cancela): ")
        if not confirmar(respuesta):
            return registrar(comando, final, "gateada-cancelada",
                             resultado=f"cancelada por el usuario (respuesta: {respuesta!r})",
                             ruta=historial, extra=extra)
        estado_log, resultado, error, det = _ejecutar_o_delegar(
            final, comando, base, permitidos, True, delegar_fn, "gateada-confirmada")
        return registrar(comando, final, estado_log, resultado=resultado, error=error,
                         ruta=historial, extra=_merge(extra, det))

    # LISTA
    estado_log, resultado, error, det = _ejecutar_o_delegar(
        final, comando, base, permitidos, False, delegar_fn, "ejecutada")
    return registrar(comando, final, estado_log, resultado=resultado, error=error,
                     ruta=historial, extra=_merge(extra, det))


def atender(comando, clasificar_fn, leer=input, base=None, permitidos=None,
            historial=None, delegar_fn=None, observar=None) -> dict:
    """Orquesta una orden de principio a fin: clasifica -> capa -> despacho, con un
    ÚNICO ciclo de repregunta para clarificaciones.

    Si la clasificación pide aclaración: pregunta, lee la respuesta, construye el texto
    enriquecido y RE-CLASIFICA desde cero (clasificador -> capa -> gate). Si la
    re-clasificación vuelve a pedir aclaración, no itera: aborta y registra
    'clarificación-sin-resolver'. `clasificar_fn(texto) -> (Clasificacion, latencia)`.
    """
    cruda, lat = clasificar_fn(comando)
    final = aplicar(cruda, comando)
    if observar:
        observar(cruda, final, lat)

    if decision_despacho(final) != "CLARIFICACION":
        return procesar(final, comando, leer=leer, base=base, permitidos=permitidos,
                        historial=historial, delegar_fn=delegar_fn)

    # Ciclo de clarificación (uno solo)
    pregunta = final.clarification_needed
    respuesta = leer(f"    [?] {pregunta}\n    Tu aclaración: ")
    enriquecido = f"{comando}. Aclaración: {respuesta}"

    cruda2, lat2 = clasificar_fn(enriquecido)
    final2 = aplicar(cruda2, enriquecido)
    if observar:
        observar(cruda2, final2, lat2)

    ctx = {"orden_original": comando, "pregunta": pregunta, "respuesta": respuesta}
    if decision_despacho(final2) == "CLARIFICACION":
        return registrar(enriquecido, final2, "clarificación-sin-resolver",
                         resultado="La re-clasificación volvió a pedir aclaración; se aborta "
                                   "la orden (un solo ciclo de repregunta).",
                         ruta=historial, extra=ctx)
    return procesar(final2, enriquecido, leer=leer, base=base, permitidos=permitidos,
                    historial=historial, delegar_fn=delegar_fn, extra=ctx)


def main() -> None:
    from clasificador import clasificar   # import diferido: no cargar ollama en tests
    asegurar_directorios()
    print("Router Hermano Ojo — Fase 2 · Sesion 2 (escribe 'salir' para terminar)\n")
    clasificar_fn = lambda c: clasificar(c, modelo=MOTOR)
    observar = lambda cr, fi, la: print("\n" + render(cr, fi, la))
    while True:
        comando = input("> ").strip()
        if comando.lower() == "salir":
            break
        if not comando:
            continue
        try:
            entrada = atender(comando, clasificar_fn, leer=input, observar=observar)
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
