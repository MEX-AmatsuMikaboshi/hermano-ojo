"""Puente de observabilidad voz↔UI (Fase 4 · Sesión 1) — lógica pura, sin pywebview.

Dos mecanismos independientes, ambos AGREGADOS al orquestador/asistente sin alterar
ninguna transición ni condición existente (la UI es un OBSERVADOR, nunca decide):

1. `notificar(tipo, datos)` / `suscribir(cb)`: pub-sub simple. Cualquier componente
   reporta un cambio de estado o un mensaje; cero o más suscriptores (la UI, y solo
   la UI) lo reciben. Un suscriptor que LANZA excepción se aísla — nunca debe tumbar
   el hilo de voz (si la UI crashea, la voz sigue funcionando intacta).
2. `registrar_espera_entrada(cb)` / `responder_entrada(texto)`: single-slot para el
   MISMO punto de código que hoy resuelve la voz (`Voz.preguntar()` en asistente.py):
   gate por voz Y clarificación por voz usan esa única función, así que un solo
   mecanismo de "alguien más puede responder esto" sirve para ambos. Primera
   respuesta (mic o UI) gana; `responder_entrada` devuelve False si ya nadie escucha
   (la pregunta ya se resolvió) — la UI puede usar eso para saber que llegó tarde.

`PROCESANDO`: lock compartido para que solo una orden (por voz O escrita desde la UI)
se procese a la vez; las respuestas al gate/clarificación NO lo usan (son parte de
una orden ya en curso).
"""
import threading

_lock_subs = threading.Lock()
_suscriptores = []

_lock_espera = threading.Lock()
_receptor_activo = {"cb": None}

PROCESANDO = threading.Lock()   # una orden (voz o UI) a la vez; ver notas arriba


def suscribir(cb):
    """Registra `cb(evento: dict)` para recibir notificaciones. Devuelve `cb`
    (úsalo tal cual con `desuscribir`)."""
    with _lock_subs:
        _suscriptores.append(cb)
    return cb


def desuscribir(cb):
    with _lock_subs:
        if cb in _suscriptores:
            _suscriptores.remove(cb)


def notificar(tipo, datos=None):
    """Notifica `{tipo, datos}` a todos los suscriptores. Un suscriptor roto se
    ignora (try/except) — un fallo de la UI NUNCA debe afectar el flujo de voz."""
    evento = {"tipo": tipo, "datos": datos or {}}
    with _lock_subs:
        actuales = list(_suscriptores)
    for cb in actuales:
        try:
            cb(evento)
        except Exception:
            pass
    return evento


def registrar_espera_entrada(cb):
    """Marca `cb(texto)` como el receptor de la respuesta pendiente (gate o
    clarificación). Solo puede haber UNO a la vez (el flujo es secuencial: no se
    pregunta algo nuevo hasta resolver lo anterior). Devuelve un token para
    `cancelar_espera_entrada`."""
    with _lock_espera:
        _receptor_activo["cb"] = cb
    return cb


def cancelar_espera_entrada(token):
    """Retira el receptor SOLO si sigue siendo el mismo (evita cancelar el de
    una pregunta más nueva por una carrera de temporización)."""
    with _lock_espera:
        if _receptor_activo["cb"] is token:
            _receptor_activo["cb"] = None


def responder_entrada(texto):
    """Punto de entrada de la UI para el gate/clarificación (Confirmar/Cancelar/
    texto libre). Devuelve True si había alguien esperando (la respuesta cuenta);
    False si ya se resolvió por otra vía (la UI llegó tarde: se descarta)."""
    with _lock_espera:
        cb = _receptor_activo["cb"]
    if cb is None:
        return False
    cb(texto)
    return True
