"""Wrapper de TTS: SAPI de Windows, voz Sabina es-MX (vía pyttsx3) — Fase 3.

`hablar(texto)` es BLOQUEANTE: garantiza el canal único (mientras suena TTS no hay
captura). Decidido en el benchmark (Sesión 1): SAPI/Sabina como default (latencia ~0,
offline, sin dependencias pesadas). Kokoro queda diferido (Fase 4).

CAUSA RAÍZ del "no se oye nada" (adenda S3): SAPI tiene su PROPIA salida de audio
(panel de voz de Windows), independiente del default del sistema. En esta laptop
apuntaba a las bocinas Realtek (con el volumen en 0) mientras el default —y los
pitidos, que van por sounddevice— era el headset JBL. La voz "sonaba" en un
dispositivo muteado y ninguna excepción podía detectarlo (fallo 100% silencioso).

ARREGLO: `hablar()` ya NO reproduce con SAPI. Sintetiza a WAV (`save_to_file`),
VERIFICA que el audio existe y dura > 0 (levanta `SintesisVacia` si no: el TTS ya
no puede fallar en silencio) y lo reproduce con sounddevice por `device`
(None = default del sistema, el MISMO canal que los pitidos; configurable con
`device_salida` en config_voz.json). Sigue siendo bloqueante.

Se conserva el fix del cierre (bug S3): si un Ctrl+C interrumpe `runAndWait()` el
loop del motor se cierra (`endLoop`) antes de propagar, y si el motor llega
pegado ('run loop already started') se resetea y se reintenta UNA vez.
"""
import os
import tempfile


class SintesisVacia(RuntimeError):
    """La síntesis no produjo audio audible: el TTS ya no falla en silencio."""


class VozTTS:
    def __init__(self, preferencia="SABINA", device=None, motor_fn=None,
                 reproducir_fn=None):
        self.preferencia = preferencia.upper()
        self.device = device               # salida sounddevice; None = default sistema
        self._motor_fn = motor_fn          # inyectables en tests (sin SAPI/bocinas)
        self._reproducir_fn = reproducir_fn

    def _motor(self):
        if self._motor_fn is not None:
            return self._motor_fn()
        import pyttsx3
        return pyttsx3.init()              # pyttsx3 reutiliza el motor del driver si vive

    @staticmethod
    def _reset(eng):
        try:
            eng.endLoop()
        except Exception:
            pass                            # si no había loop abierto, no pasa nada

    def _sintetizar(self, texto, ruta):
        """Sintetiza `texto` a un WAV en `ruta` con SAPI (sin reproducir)."""
        eng = self._motor()
        for v in eng.getProperty("voices"):
            if self.preferencia in v.id.upper() or "ES-MX" in v.id.upper():
                eng.setProperty("voice", v.id)
                break
        try:
            eng.save_to_file(texto, ruta)
            eng.runAndWait()
        except KeyboardInterrupt:
            # Ctrl+C a media síntesis: cerrar el loop para no dejar el motor pegado.
            self._reset(eng)
            raise
        except RuntimeError:
            # Motor pegado por una interrupción previa: resetear y reintentar una vez.
            self._reset(eng)
            eng.save_to_file(texto, ruta)
            eng.runAndWait()

    def _reproducir(self, audio, sr):
        if self._reproducir_fn is not None:
            return self._reproducir_fn(audio, sr, self.device)
        import sounddevice as sd
        try:
            sd.play(audio, sr, device=self.device)
            sd.wait()                       # bloquea hasta terminar (canal único)
        except KeyboardInterrupt:
            sd.stop()
            raise

    def hablar(self, texto):
        import soundfile as sf
        fd, ruta = tempfile.mkstemp(suffix=".wav", prefix="ho_tts_")
        os.close(fd)
        try:
            self._sintetizar(texto, ruta)
            if not os.path.exists(ruta) or os.path.getsize(ruta) == 0:
                raise SintesisVacia(f"SAPI no generó audio para: {texto[:60]!r}")
            audio, sr = sf.read(ruta)
            if len(audio) == 0:
                raise SintesisVacia(f"SAPI generó un WAV vacío para: {texto[:60]!r}")
        finally:
            try:
                os.remove(ruta)
            except OSError:
                pass
        self._reproducir(audio, sr)
