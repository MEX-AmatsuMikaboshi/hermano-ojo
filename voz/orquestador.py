"""Orquestador de voz (Fase 3 · Sesión 2) — lógica pura, sin audio.

La voz es una capa de I/O DELANTE del router: este módulo NO modifica el contrato
(clasificador → capa de riesgo → gate → ejecutores/delegado). Reutiliza las piezas
existentes de `cli.py` (`decision_despacho`, `_ejecutar_o_delegar`, `_merge`,
`_delegar_default`) y solo cambia CÓMO se pregunta/responde: por voz.

Depende de un objeto `voz` con dos métodos (inyectable en tests):
  - `hablar(texto)`            -> reproduce TTS (bloqueante; canal único)
  - `preguntar(texto) -> str|None` -> habla, captura por PTT, transcribe; None si
                                       timeout / sin captura / error de STT

Política del gate por voz (más estricta que la de teclado): SOLO 'sí' o 'confirmo'
(normalizados) aprueban. Silencio, timeout, texto vacío, error de STT o cualquier
otra palabra CANCELAN. Un STT que oye mal solo puede cancelar de más, nunca aprobar.

Fase 4 · Sesión 1: se agregaron llamadas a `notificador.notificar(tipo, datos)` en
los puntos de transición (procesando/gateado/clarificacion/tarea_en_fondo/anuncio)
para que la UI observe el estado real — SON SOLO HOOKS DE OBSERVABILIDAD, no alteran
ninguna condición de despacho existente. El gate y la clarificación siguen resolviendo
por el MISMO `voz.preguntar()` de siempre; ahora ese método (en `asistente.py`) también
puede resolver por una respuesta de la UI vía `notificador.registrar_espera_entrada`.
"""
import os
import re
import sys
import unicodedata
from pathlib import Path

os.environ.setdefault("HO_PROMPT_VERSION", "v2")   # motor decidido = gemma + v2
sys.path.insert(0, str(Path(__file__).parent.parent / "router"))

from riesgo import aplicar
from log import registrar
from config import SANDBOX, DIRECTORIOS_PERMITIDOS
from cli import decision_despacho, _ejecutar_o_delegar, _merge, _delegar_default
from notificador import notificar

CONFIRMACIONES = {"si", "confirmo"}       # exactas (tras normalizar)
TIMEOUT_RESPUESTA = 15                     # s sin PTT -> cancela / aborta


def normalizar(texto):
    """minúsculas, sin acentos ni puntuación, espacios colapsados."""
    t = unicodedata.normalize("NFD", (texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def es_valida(texto):
    """True si la transcripción sirve como orden (≥2 palabras). Para el enunciado
    inicial; las respuestas de clarificación pueden ser de 1 palabra."""
    return bool(texto) and len(str(texto).split()) >= 2


def confirmar_voz(respuesta):
    """True SOLO si la respuesta normalizada es exactamente 'si' o 'confirmo'.
    None / vacío / cualquier otra cosa -> False (cancela)."""
    if not respuesta:
        return False
    return normalizar(respuesta) in CONFIRMACIONES


def construir_anuncio_gate(final, comando):
    """Frase corta que dice QUÉ se va a ejecutar antes de pedir confirmación."""
    objeto = (final.params.target or "").strip() or "eso"
    return (f"Voy a {final.action} {objeto}. Es destructivo. "
            f"Mantén la tecla y di sí o confirmo para ejecutar.")


def resumen_hablado(estado, resultado, error):
    """Respuesta hablada CORTA (una frase; nunca lee JSONs ni rutas)."""
    if estado == "rechazada":
        # Distinguir "no es una acción ejecutable" (conversacion/desconocido) de un
        # rechazo por lista blanca/seguridad: el primero no debe sonar a bloqueo.
        if error and "no ejecutable" in error:
            return "Eso no es una acción que pueda ejecutar todavía."
        return "No pude hacerlo, quedó fuera de lo permitido."
    return {
        "ejecutada": "Listo, hecho.",
        "gateada-confirmada": "Listo, hecho.",
        "delegada-ejecutada": "Listo, terminé la tarea.",
        "gateada-cancelada": "Cancelado, no ejecuté nada.",
        "no-soportada": "Eso todavía no lo puedo hacer.",
        "delegada-error": "Hubo un error al hacer la tarea.",
    }.get(estado, "Listo.")


def _echo(etiqueta, cruda, final):
    print(f"[{etiqueta}] modelo={cruda.intent}/{cruda.action}/{cruda.risk} "
          f"-> post-capa={final.intent}/{final.risk} decision={decision_despacho(final)}")


def _delegar_en_fondo(final, comando, voz, base, permitidos, fondo, extra, historial):
    """Delegación asíncrona (Fase 3 · S3): lanza el hilo y responde de inmediato.

    Se llama SOLO post-gate (LISTA, o GATEADA ya confirmada por voz). Si ya hay
    una tarea en fondo, NO encola: lo dice y registra 'delegada-rechazada-ocupado'.
    """
    if not fondo.lanzar(final, comando, base, permitidos,
                        historial=historial, extra=extra):
        e = registrar(comando, final, "delegada-rechazada-ocupado",
                      error=f"ya hay una tarea delegada en curso: {fondo.descripcion!r}",
                      extra=extra, ruta=historial)
        voz.hablar("Todavía estoy con la tarea anterior. En cuanto termine te aviso "
                   "y me la vuelves a pedir.")
        return e
    e = registrar(comando, final, "delegada-en-fondo",
                  resultado="delegación lanzada en fondo; el resultado se anuncia en IDLE",
                  extra=extra, ruta=historial)
    notificar("tarea_en_fondo", {"orden": comando, "descripcion": fondo.descripcion})
    voz.hablar("Va, se lo encargué a Claude Code. Te aviso cuando termine.")
    return e


def _despachar(final, comando, voz, base, permitidos, delegar_fn, extra, historial,
               fondo=None):
    """Ejecuta/delega o gatea por voz, registra y habla el resultado.

    Con `fondo` (DelegadorFondo) las órdenes claude_code se delegan ASÍNCRONAS
    post-gate; sin `fondo` se conserva el camino síncrono (compat y tests).
    """
    if decision_despacho(final) == "GATEADA":
        pregunta_gate = construir_anuncio_gate(final, comando)
        notificar("gateado", {"orden": comando, "pregunta": pregunta_gate})
        resp = voz.preguntar(pregunta_gate)
        if not confirmar_voz(resp):
            e = registrar(comando, final, "gateada-cancelada",
                          resultado=f"cancelada por voz (respuesta: {resp!r})",
                          extra=extra, ruta=historial)
            voz.hablar(resumen_hablado("gateada-cancelada", None, None))
            return e
        if final.intent == "claude_code" and fondo is not None:
            return _delegar_en_fondo(final, comando, voz, base, permitidos,
                                     fondo, extra, historial)
        estado, res, err, det = _ejecutar_o_delegar(
            final, comando, base, permitidos, True, delegar_fn, "gateada-confirmada")
    else:  # LISTA
        if final.intent == "claude_code" and fondo is not None:
            return _delegar_en_fondo(final, comando, voz, base, permitidos,
                                     fondo, extra, historial)
        estado, res, err, det = _ejecutar_o_delegar(
            final, comando, base, permitidos, False, delegar_fn, "ejecutada")

    e = registrar(comando, final, estado, resultado=res, error=err,
                  extra=_merge(extra, det), ruta=historial)
    voz.hablar(resumen_hablado(estado, res, err))
    return e


def anunciar_pendientes(voz, historial=None, cola=None):
    """Drena la cola de eventos y habla cada anuncio (SOLO llamar en IDLE).

    Cada anuncio se registra en historial.jsonl con canal='proactivo'. Devuelve
    cuántos anuncios se hablaron. `cola` inyectable para tests.
    """
    from eventos import drenar
    hablados = 0
    for ev in drenar(cola):
        registrar(ev["mensaje_hablable"],
                  {"tipo": ev["tipo"], "datos": ev["datos"]},
                  "anuncio", ruta=historial,
                  extra={"canal": "proactivo", "publicado": ev["timestamp"]})
        notificar("anuncio", {"tipo_evento": ev["tipo"], "mensaje": ev["mensaje_hablable"],
                              "datos": ev["datos"]})
        voz.hablar(ev["mensaje_hablable"])
        hablados += 1
    return hablados


def atender_voz(comando, transcripcion_cruda, clasificar_fn, voz,
                base=None, permitidos=None, delegar_fn=None, historial=None,
                fondo=None):
    """Orquesta una orden por voz: clasifica -> capa -> [clarifica 1 ciclo | gate | ejecuta].

    `clasificar_fn(texto) -> (Clasificacion, latencia)`. Registra en historial.jsonl con
    canal='voz' y la transcripción cruda. Devuelve la entrada de log.
    `fondo` (DelegadorFondo, opcional): con él, claude_code se delega en fondo
    post-gate con respuesta inmediata; sin él, camino síncrono de la Sesión 2.
    """
    base = base if base is not None else SANDBOX
    permitidos = permitidos if permitidos is not None else DIRECTORIOS_PERMITIDOS
    delegar_fn = delegar_fn if delegar_fn is not None else _delegar_default
    extra = {"canal": "voz", "transcripcion_cruda": transcripcion_cruda}

    notificar("procesando", {"comando": comando, "transcripcion_cruda": transcripcion_cruda})
    cruda, _ = clasificar_fn(comando)
    final = aplicar(cruda, comando)
    _echo("orden", cruda, final)

    if decision_despacho(final) == "CLARIFICACION":
        notificar("clarificacion", {"orden": comando, "pregunta": final.clarification_needed})
        resp = voz.preguntar(final.clarification_needed)
        if not resp:   # timeout / vacío / error de STT -> abortar
            e = registrar(comando, final, "clarificación-sin-resolver",
                          resultado="sin respuesta válida a la aclaración",
                          extra=extra, ruta=historial)
            voz.hablar("No te entendí, cancelo la orden.")
            return e
        enriquecido = f"{comando}. Aclaración: {resp}"
        cruda2, _ = clasificar_fn(enriquecido)
        final2 = aplicar(cruda2, enriquecido)
        _echo("re-clasificacion", cruda2, final2)
        ctx = {**extra, "orden_original": comando,
               "pregunta": final.clarification_needed, "respuesta": resp}
        if decision_despacho(final2) == "CLARIFICACION":
            e = registrar(enriquecido, final2, "clarificación-sin-resolver",
                          resultado="doble clarificación: se aborta (un solo ciclo)",
                          extra=ctx, ruta=historial)
            voz.hablar("Sigo sin entender, cancelo la orden.")
            return e
        return _despachar(final2, enriquecido, voz, base, permitidos, delegar_fn,
                          ctx, historial, fondo=fondo)

    return _despachar(final, comando, voz, base, permitidos, delegar_fn,
                      extra, historial, fondo=fondo)
