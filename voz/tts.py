"""Wrapper de TTS: SAPI de Windows, voz Sabina es-MX (vía pyttsx3) — Fase 3 · Sesión 2.

`hablar(texto)` es BLOQUEANTE: garantiza el canal único (mientras suena TTS no hay
captura). Decidido en el benchmark (Sesión 1): SAPI/Sabina como default (latencia ~0,
offline, sin dependencias pesadas). Kokoro queda diferido.
"""


class VozTTS:
    def __init__(self, preferencia="SABINA"):
        self.preferencia = preferencia.upper()

    def hablar(self, texto):
        import pyttsx3
        eng = pyttsx3.init()   # motor fresco por llamada: evita el estado pegado de pyttsx3
        for v in eng.getProperty("voices"):
            if self.preferencia in v.id.upper() or "ES-MX" in v.id.upper():
                eng.setProperty("voice", v.id)
                break
        eng.say(texto)
        eng.runAndWait()       # bloquea hasta terminar de hablar (canal único)
