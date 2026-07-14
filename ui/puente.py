"""Puente JS↔Python (Fase 4 · Sesión 1) — cero estética, cero lógica de decisión.

Expone SOLO 3 entradas a JS vía `window.pywebview.api.*` (decisión #3 del brief):
  - responder_gate(respuesta)       -> Confirmar/Cancelar del gate
  - responder_clarificacion(texto)  -> texto libre de la clarificación
  - enviar_orden(texto)             -> orden escrita

Las dos primeras usan el MISMO mecanismo que ya resuelve la voz
(`notificador.responder_entrada`, consumido por `Voz.preguntar()` en
`voz/asistente.py`): no hay una implementación paralela del gate para la UI,
es literalmente el mismo punto de código con una segunda fuente de entrada.
Primera respuesta (voz o clic) gana; la tardía se descarta sin efecto.

`enviar_orden` entra al pipeline por `orquestador.atender_voz` — la MISMA
función que usa el ciclo de voz tras el STT (no se duplica lógica del router;
ver FASE4_SESION1.md para la razón de no usar `router/cli.py` aquí: ese CLI es
el camino de teclado histórico sin soporte de fondo/eventos, y `atender_voz`
es ya el punto de entrada compartido real de esta fase).
"""
import threading

from notificador import responder_entrada, PROCESANDO, notificar


class PuenteUI:
    """Object pasado como `js_api` a `webview.create_window`: cada método
    público queda expuesto en `window.pywebview.api.<nombre>` del lado JS."""

    def __init__(self, voz, clasificar_fn, fondo):
        # Privados (guion bajo): `js_api=` expone los miembros públicos del
        # objeto a JS; estos son estado interno, no entradas de la UI.
        self._voz = voz
        self._clasificar_fn = clasificar_fn
        self._fondo = fondo

    def responder_gate(self, respuesta):
        """Confirmar/Cancelar. Cualquier texto que no sea 'confirmo'/'sí'
        cancela (misma política que `confirmar_voz`, sin duplicarla: la
        evalúa `orquestador._despachar` como siempre). Devuelve True si
        alguien seguía esperando esta respuesta (False = llegó tarde)."""
        return responder_entrada(respuesta)

    def responder_clarificacion(self, texto):
        """Texto libre de la clarificación — mismo mecanismo que el gate."""
        return responder_entrada(texto)

    def enviar_orden(self, texto):
        """Orden escrita: entra al pipeline por el mismo `atender_voz` que la
        voz. Si ya hay una orden en curso (voz o UI), se avisa y NO se
        encola (misma política que 'todavía estoy con la tarea anterior')."""
        texto = (texto or "").strip()
        if not texto:
            return {"ok": False, "motivo": "vacio"}
        if not PROCESANDO.acquire(blocking=False):
            notificar("mensaje", {"tipo": "ocupado",
                                  "texto": "Estoy procesando otra orden, espera."})
            return {"ok": False, "motivo": "ocupado"}

        def trabajo():
            try:
                from orquestador import atender_voz
                atender_voz(texto, texto, self._clasificar_fn, self._voz, fondo=self._fondo)
                notificar("idle", {})
            finally:
                PROCESANDO.release()

        threading.Thread(target=trabajo, name="orden-ui", daemon=True).start()
        return {"ok": True}
