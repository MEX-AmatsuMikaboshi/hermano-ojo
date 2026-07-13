"""Feedback sonoro del push-to-talk (Fase 3 · Sesión 2).

Dos tonos cortos generados localmente con numpy (sin dependencias nuevas):
  - inicio: tono agudo ascendente suave -> "grabando".
  - fin: tono grave descendente -> "captura terminada, procesando".

Se reproducen de forma NO bloqueante: el ring buffer ya está grabando, así que el
pitido no retrasa la captura. Sus duraciones son conocidas y fijas por si hubiera que
recortarlas del audio (no se espera contaminación).
"""
import numpy as np

SR = 16000
DUR_INICIO_MS = 120
DUR_FIN_MS = 150


def _tono(f0, f1, ms, vol=0.22):
    """Seno con glissando f0->f1 y fundido de entrada/salida (anti-click)."""
    n = int(SR * ms / 1000)
    t = np.linspace(0, ms / 1000, n, endpoint=False)
    freq = np.linspace(f0, f1, n)
    onda = np.sin(2 * np.pi * freq * t).astype(np.float32)
    fade = int(SR * 0.012)   # 12 ms
    env = np.ones(n, dtype=np.float32)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    return (onda * env * vol).astype(np.float32)


class Sonidos:
    """Reproductor de los pitidos. `silencioso=True` los desactiva (tests)."""

    def __init__(self, silencioso=False):
        self.silencioso = silencioso
        self.inicio_wave = _tono(660, 990, DUR_INICIO_MS)     # asciende
        self.fin_wave = _tono(620, 380, DUR_FIN_MS)           # desciende

    def _reproduce(self, onda):
        if self.silencioso:
            return
        try:
            import sounddevice as sd
            sd.play(onda, SR)   # NO bloqueante: no retrasa la captura
        except Exception:
            pass                # el audio de salida nunca debe tumbar el asistente

    def inicio(self):
        self._reproduce(self.inicio_wave)

    def fin(self):
        self._reproduce(self.fin_wave)
