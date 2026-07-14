"""Captura push-to-talk con stream persistente y pre-roll (Fase 3 · Sesión 2).

Resuelve el HALLAZGO CRÍTICO de la Sesión 1 (corte de arranque que perdía el verbo
inicial): el micrófono se abre UNA vez al arranque y graba continuamente en un ring
buffer. Al presionar la hotkey se toma el audio desde ~0.5 s ANTES de la presión
(pre-roll) hasta soltarla, así el inicio del habla nunca se pierde.

`RingBufferPreroll` es lógica pura (unit-testeable sin micrófono). `CapturaPTT` añade
el stream de sounddevice, la hotkey global (pynput) y los pitidos.
"""
import time
from collections import deque

import numpy as np


class RingBufferPreroll:
    """Buffer con pre-roll. `push()` alimenta audio en bloques; entre `iniciar()` y
    `terminar()` acumula la captura, que arranca con el pre-roll ya grabado."""

    def __init__(self, sr=16000, preroll_s=0.5):
        self.sr = sr
        self.max_pre = int(sr * preroll_s)
        self.preroll = deque()
        self.pre_total = 0
        self.captura = None
        self.grabando = False

    def push(self, bloque):
        bloque = np.asarray(bloque, dtype=np.float32).reshape(-1)
        if self.grabando:
            self.captura.append(bloque)
        self.preroll.append(bloque)
        self.pre_total += len(bloque)
        # recortar el pre-roll a ~max_pre muestras (conserva algo de margen)
        while len(self.preroll) > 1 and self.pre_total - len(self.preroll[0]) >= self.max_pre:
            self.pre_total -= len(self.preroll.popleft())

    def iniciar(self):
        pre = np.concatenate(list(self.preroll)) if self.preroll else np.zeros(0, np.float32)
        if len(pre) > self.max_pre:
            pre = pre[-self.max_pre:]
        self.captura = [pre]
        self.grabando = True

    def terminar(self):
        self.grabando = False
        audio = np.concatenate(self.captura) if self.captura else np.zeros(0, np.float32)
        self.captura = None
        return audio


class CapturaPTT:
    """Stream de micrófono persistente + hotkey push-to-talk + pitidos."""

    def __init__(self, sr=16000, preroll_s=0.5, hotkey="f8", device=None, sonidos=None):
        self.sr = sr
        self.hotkey_nombre = hotkey
        self.device = device
        self.ring = RingBufferPreroll(sr, preroll_s)
        if sonidos is None:
            from sonidos import Sonidos
            sonidos = Sonidos()
        self.sonidos = sonidos
        self._presionada = False
        self._stream = None
        self._listener = None
        self._hotkey = None
        self._cb = 0          # bloques recibidos por el callback (diagnóstico)
        self._status = None   # último status/xrun del stream

    def _callback(self, indata, frames, t, status):
        self._cb += 1
        if status:
            self._status = str(status)
        # IMPRESCINDIBLE copiar: `indata` es una vista a un buffer que PortAudio
        # reutiliza en cada callback; sin copia el ring buffer guarda referencias
        # que quedan sobrescritas (audio en silencio).
        mono = indata[:, 0] if indata.ndim > 1 else indata.reshape(-1)
        self.ring.push(mono.copy())

    def iniciar_stream(self):
        import sounddevice as sd
        from pynput import keyboard
        self._hotkey = getattr(keyboard.Key, self.hotkey_nombre)
        self._stream = sd.InputStream(samplerate=self.sr, channels=1, dtype="float32",
                                      device=self.device, callback=self._callback)
        self._stream.start()
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()

    def _on_press(self, key):
        if key == self._hotkey:
            self._presionada = True

    def _on_release(self, key):
        if key == self._hotkey:
            self._presionada = False

    def capturar_una_orden(self, timeout=None, on_inicio=None):
        """Espera la presión de la hotkey (hasta `timeout` s), graba hasta soltarla y
        devuelve el audio (numpy 16 kHz mono). None si vence el timeout sin presión.

        `on_inicio()` (opcional, Fase 4 · S1): se llama justo cuando arranca la
        grabación (hotkey presionada) — hook de observabilidad para la UI (estado
        'capturando'); por defecto None, comportamiento idéntico a antes.
        """
        t0 = time.time()
        while not self._presionada:
            if timeout is not None and time.time() - t0 > timeout:
                return None
            time.sleep(0.02)
        self.ring.iniciar()
        self.sonidos.inicio()          # no bloqueante; el ring ya venía grabando
        if on_inicio is not None:
            on_inicio()
        while self._presionada:
            time.sleep(0.02)
        audio = self.ring.terminar()
        self.sonidos.fin()
        return audio

    def cerrar(self):
        try:
            if self._stream:
                self._stream.stop(); self._stream.close()
        finally:
            if self._listener:
                self._listener.stop()
