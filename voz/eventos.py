"""Cola de eventos proactivos (Fase 3 · Sesión 3).

Canal thread-safe (queue.Queue) entre el trabajo en fondo (delegación asíncrona;
en Fase 5, recordatorios) y el loop del asistente. REGLA DECIDIDA: los anuncios
SOLO se hablan en estado IDLE; si hay una orden en curso, el evento espera aquí.
Nunca se interrumpe a Gabriel.

`publicar()` es una función simple que cualquier componente puede llamar desde
cualquier hilo. `drenar()` la llama únicamente el loop del asistente en IDLE.

Evento = dict con:
  tipo             : 'tarea_terminada' | 'tarea_fallida' | 'acceso_denegado_delegado'
                     (conjunto abierto: la cola está diseñada para crecer)
  mensaje_hablable : frase CORTA lista para el TTS (una frase + qué tarea era)
  timestamp        : ISO, momento de publicación
  datos            : dict opcional con contexto (orden, resumen, herramienta...)
"""
import queue
from datetime import datetime

TIPOS_CONOCIDOS = {"tarea_terminada", "tarea_fallida", "acceso_denegado_delegado"}

_cola = queue.Queue()   # cola global del proceso; queue.Queue ya es thread-safe


def publicar(tipo, mensaje_hablable, datos=None, cola=None):
    """Publica un evento para anunciarlo cuando el asistente esté en IDLE.

    Llamable desde cualquier hilo. Un `tipo` fuera de los conocidos NO se
    rechaza (el conjunto es abierto). `cola` inyectable para tests.
    Devuelve el evento publicado.
    """
    evento = {
        "tipo": tipo,
        "mensaje_hablable": mensaje_hablable,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "datos": datos or {},
    }
    (cola if cola is not None else _cola).put(evento)
    return evento


def drenar(cola=None):
    """Devuelve TODOS los eventos pendientes (FIFO) sin bloquear; [] si no hay.

    Pensada para llamarse solo desde el loop del asistente en IDLE: ese es el
    único momento en que un anuncio puede hablarse.
    """
    c = cola if cola is not None else _cola
    eventos = []
    while True:
        try:
            eventos.append(c.get_nowait())
        except queue.Empty:
            return eventos


def pendientes(cola=None):
    """Cantidad aproximada de eventos en espera (informativo)."""
    return (cola if cola is not None else _cola).qsize()
