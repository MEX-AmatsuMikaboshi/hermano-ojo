"""Wrapper de STT: faster-whisper small (int8, CPU) — Fase 3 · Sesión 2.

El modelo se carga UNA vez en __init__ y queda caliente; no se recarga por orden.
Decidido en el benchmark (Sesión 1): small da la mejor precisión de routing.
"""
import numpy as np


class STT:
    def __init__(self, size="small", compute_type="int8"):
        from faster_whisper import WhisperModel
        self.modelo = WhisperModel(size, device="cpu", compute_type=compute_type)

    def transcribir(self, audio):
        """Transcribe audio numpy float32 16 kHz mono -> texto (español)."""
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if len(audio) < 1600:          # < 0.1 s: nada útil
            return ""
        segs, _ = self.modelo.transcribe(audio, language="es", beam_size=1)  # greedy
        return " ".join(s.text for s in segs).strip()
