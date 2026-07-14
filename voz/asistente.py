"""Asistente de voz push-to-talk (Fase 3 · Sesión 3) — entrada principal.

Loop de estados:  IDLE → (F8 mantenida) CAPTURANDO → PROCESANDO (STT → router) →
[EJECUTA y habla | GATE por voz | CLARIFICACIÓN por voz | DELEGA EN FONDO] → IDLE.

Sesión 3: en IDLE el loop drena la cola de eventos y habla los anuncios proactivos
(resultado de tareas en fondo, denegaciones del delegado). La espera de la hotkey
usa un timeout corto para volver a IDLE y anunciar; un anuncio NUNCA interrumpe
una orden en curso (la cola espera). Las órdenes claude_code se delegan en fondo
(respuesta inmediata); las locales pueden ejecutarse mientras tanto.

Un solo canal de audio: mientras suena el TTS no hay captura. La voz se SUMA a la
observabilidad de consola, no la sustituye. El router (clasificador → capa → gate →
ejecutores/delegado) se reutiliza intacto vía `orquestador.atender_voz`.

Cierre (semántica real, validada en vivo): el Ctrl+C de la consola llega TAMBIÉN al
proceso delegado (Windows lo manda a todo el grupo de la consola), así que la tarea
en fondo casi siempre se interrumpe ahí mismo. El asistente AVISA, espera el hilo
(rápido; acotado por el timeout de delegar si el hijo sobreviviera) y ANUNCIA cómo
quedó la tarea antes de cerrarse: cancelación limpia y avisada, no silenciosa.

Uso:  cd voz && python asistente.py       (mantén F8 para hablar; Ctrl+C para salir)
"""
import os
os.environ.setdefault("HO_PROMPT_VERSION", "v2")
import json
import time
import statistics
from pathlib import Path

from orquestador import atender_voz, anunciar_pendientes, es_valida, TIMEOUT_RESPUESTA
from fondo import DelegadorFondo
from stt import STT
from tts import VozTTS
from captura import CapturaPTT
from sonidos import Sonidos

# Cada cuánto vuelve el loop a IDLE (sin presión de hotkey) para drenar anuncios.
INTERVALO_ANUNCIOS = 0.5

CONFIG = Path(__file__).parent / "config_voz.json"


def cargar_config():
    cfg = {"hotkey": "f8", "preroll_s": 0.5, "device": None, "device_salida": None}
    if CONFIG.exists():
        try:
            cfg.update({k: v for k, v in json.loads(CONFIG.read_text(encoding="utf-8")).items()
                        if not k.startswith("_")})
        except Exception as e:
            print(f"[config] no se pudo leer config_voz.json ({e}); uso valores por defecto")
    return cfg


def elegir_dispositivo(preset=None):
    """Lista micrófonos y deja elegir uno (como grabar_set.py). Enter = default."""
    import sounddevice as sd
    print("\n=== Micrófonos disponibles ===")
    entradas = []
    try:
        default_in = sd.default.device[0]
    except Exception:
        default_in = None
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            entradas.append(i)
            marca = "  <- default del sistema" if i == default_in else ""
            print(f"  [{i}] {d['name']} ({int(d['default_samplerate'])} Hz){marca}")
    if preset is not None:
        print(f"(config_voz.json fija device={preset})")
        return preset
    print("Elige el micrófono INTEGRADO de la laptop (Realtek Microphone Array).")
    resp = input("Número (Enter = default del sistema): ").strip()
    if not resp:
        return None
    try:
        idx = int(resp)
        if idx in entradas:
            return idx
    except ValueError:
        pass
    print("  -> no válido, uso el default del sistema.")
    return None


def prueba_microfono(device, sr=16000, seg=2.0):
    """Graba unos segundos y reporta el nivel pico para confirmar que el mic capta."""
    import sounddevice as sd
    import numpy as np
    print(f"\nProbando micrófono {seg:.0f} s... habla algo ahora.")
    try:
        audio = sd.rec(int(sr * seg), samplerate=sr, channels=1, dtype="float32", device=device)
        sd.wait()
    except Exception as e:
        print(f"  no se pudo grabar en ese dispositivo: {e}")
        return 0.0
    pico = float(np.abs(audio).max())
    estado = "OK, te escucha" if pico > 0.02 else "MUY BAJO: ¿es el mic correcto? ¿está muteado?"
    print(f"  nivel pico: {pico:.3f}  -> {estado}")
    return pico


class Voz:
    """Interfaz de voz que consume el orquestador: hablar() y preguntar()."""

    def __init__(self, tts, captura, stt):
        self.tts = tts
        self.captura = captura
        self.stt = stt

    def hablar(self, texto):
        print(f"[TTS] {texto}")
        self.tts.hablar(texto)

    def preguntar(self, texto):
        """Habla la pregunta, captura la respuesta por PTT (con timeout) y transcribe."""
        self.hablar(texto)
        audio = self.captura.capturar_una_orden(timeout=TIMEOUT_RESPUESTA)
        if audio is None:
            print("[voz] sin respuesta (timeout)")
            return None
        txt = self.stt.transcribir(audio)
        print(f"[STT respuesta] {txt!r}")
        return txt or None


def main():
    from clasificador import clasificar   # import diferido (router / ollama)
    cfg = cargar_config()

    # Elegir micrófono y confirmar que capta ANTES de cargar nada pesado.
    device = elegir_dispositivo(cfg["device"])
    while True:
        pico = prueba_microfono(device)
        if pico > 0.02:
            break
        r = input("Nivel bajo. Enter = reelegir micrófono, s = seguir igual: ").strip().lower()
        if r == "s":
            break
        device = elegir_dispositivo(None)

    print("\nCargando STT faster-whisper small (una vez)...")
    stt = STT("small")
    # La voz sale por sounddevice (device_salida; null = default del sistema, el
    # mismo canal que los pitidos) — NUNCA por la salida propia de SAPI (adenda S3).
    tts = VozTTS(device=cfg["device_salida"])
    print(f"[audio] salida de la voz: "
          f"{'default del sistema' if cfg['device_salida'] is None else cfg['device_salida']}")
    captura = CapturaPTT(preroll_s=cfg["preroll_s"], hotkey=cfg["hotkey"],
                         device=device, sonidos=Sonidos())
    captura.iniciar_stream()
    voz = Voz(tts, captura, stt)
    clasificar_fn = lambda c: clasificar(c, modelo="gemma3:4b")
    fondo = DelegadorFondo()   # delegación asíncrona: UNA tarea en fondo a la vez

    print(f"\n=== Asistente de voz listo. Mantén {cfg['hotkey'].upper()} para hablar. "
          f"Ctrl+C para salir. ===\n")
    tts.hablar("Asistente listo.")

    latencias = []
    try:
        while True:
            # IDLE: drenar la cola y hablar los anuncios pendientes ANTES de esperar
            # la hotkey. La espera usa timeout corto para volver aquí periódicamente;
            # así un resultado de fondo se anuncia en segundos, nunca a media orden.
            n = anunciar_pendientes(voz)
            if n:
                print(f"[proactivo] {n} anuncio(s) hablado(s)")
            audio = captura.capturar_una_orden(timeout=INTERVALO_ANUNCIOS)
            if audio is None:                              # sin presión: sigue en IDLE
                continue
            t0 = time.time()                               # tecla soltada -> empieza el reloj
            import numpy as _np
            _pico = float(_np.abs(audio).max()) if len(audio) else 0.0
            print(f"\n[captura] {len(audio) / 16000:.1f} s, nivel {_pico:.2f}")
            texto = stt.transcribir(audio)
            print(f"[STT] {texto!r}")
            if not es_valida(texto):
                voz.hablar("No te entendí, repite por favor.")
                continue
            print("[procesando la orden con gemma (~10 s)...]")
            atender_voz(texto, texto, clasificar_fn, voz, fondo=fondo)
            lat = time.time() - t0                         # -> fin de la respuesta hablada
            latencias.append(lat)
            print(f"[latencia total] {lat:.1f} s")
    except KeyboardInterrupt:
        print("\nSaliendo...")
    finally:
        if fondo.ocupado():
            # Cierre limpio: avisar, esperar el hilo (el Ctrl+C suele haber matado ya
            # al delegado hijo) y anunciar el desenlace antes de cerrar.
            print(f"[cierre] tarea en fondo: {fondo.descripcion!r}; "
                  f"espero el desenlace y lo anuncio...")
            voz.hablar("Espera, tenía una tarea en fondo. Te digo cómo quedó y me cierro.")
            fondo.esperar()
            anunciar_pendientes(voz)   # anunciar el desenlace antes de cerrar
        captura.cerrar()
        if latencias:
            print(f"\nLatencia total por orden — p50: {statistics.median(latencias):.1f} s "
                  f"(n={len(latencias)}, min={min(latencias):.1f}, max={max(latencias):.1f})")


if __name__ == "__main__":
    main()
