"""Wrapper de TTS: SAPI de Windows, voz Sabina es-MX (vía pyttsx3) — Fase 3.

`hablar(texto)` es BLOQUEANTE: garantiza el canal único (mientras suena TTS no hay
captura). Decidido en el benchmark (Sesión 1): SAPI/Sabina como default (latencia ~0,
offline, sin dependencias pesadas). Kokoro queda diferido (Fase 4).

Bug real del cierre (validación en vivo S3): un Ctrl+C a media frase interrumpe
`runAndWait()` y deja el motor "en loop"; pyttsx3 reutiliza ese motor y la SIGUIENTE
llamada tronaba con 'run loop already started' (crasheaba el aviso de cierre).
Arreglo: al interrumpir se cierra el loop (`endLoop`) antes de propagar, y si aun
así el motor llega pegado, se resetea y se reintenta UNA vez.
"""


class VozTTS:
    def __init__(self, preferencia="SABINA", motor_fn=None):
        self.preferencia = preferencia.upper()
        self._motor_fn = motor_fn      # inyectable en tests (sin SAPI real)

    def _motor(self):
        if self._motor_fn is not None:
            return self._motor_fn()
        import pyttsx3
        return pyttsx3.init()          # pyttsx3 reutiliza el motor del driver si vive

    @staticmethod
    def _reset(eng):
        try:
            eng.endLoop()
        except Exception:
            pass                        # si no había loop abierto, no pasa nada

    def hablar(self, texto):
        eng = self._motor()
        for v in eng.getProperty("voices"):
            if self.preferencia in v.id.upper() or "ES-MX" in v.id.upper():
                eng.setProperty("voice", v.id)
                break
        try:
            eng.say(texto)
            eng.runAndWait()           # bloquea hasta terminar de hablar (canal único)
        except KeyboardInterrupt:
            # Ctrl+C a media frase: cerrar el loop para no dejar el motor pegado
            # (sin esto, la siguiente llamada muere con 'run loop already started').
            self._reset(eng)
            raise
        except RuntimeError:
            # Motor pegado por una interrupción previa: resetear y reintentar una vez.
            self._reset(eng)
            eng.say(texto)
            eng.runAndWait()
