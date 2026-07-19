"""Asistente de voz push-to-talk (Fase 4 · Sesión 1) — entrada principal.

Loop de estados:  IDLE → (F8 mantenida) CAPTURANDO → PROCESANDO (STT → router) →
[EJECUTA y habla | GATE por voz | CLARIFICACIÓN por voz | DELEGA EN FONDO] → IDLE.

Sesión 3: en IDLE el loop drena la cola de eventos y habla los anuncios proactivos
(resultado de tareas en fondo, denegaciones del delegado). La espera de la hotkey
usa un timeout corto para volver a IDLE y anunciar; un anuncio NUNCA interrumpe
una orden en curso (la cola espera). Las órdenes claude_code se delegan en fondo
(respuesta inmediata); las locales pueden ejecutarse mientras tanto.

Sesión 4 · S1: el loop se extrajo a `ejecutar_bucle()` para que la UI (pywebview,
`ui\\ventana.py`) y la consola compartan EXACTAMENTE el mismo código — la UI es un
observador vía `notificador.notificar()`, cero lógica propia. Con o sin ventana
(`config_voz.json: "ui": true/false`) el comportamiento del pipeline es idéntico;
sin ventana es exactamente el de cierre de Fase 3 (misma función, mismos prints).

Un solo canal de audio: mientras suena el TTS no hay captura. La voz se SUMA a la
observabilidad de consola, no la sustituye. El router (clasificador → capa → gate →
ejecutores/delegado) se reutiliza intacto vía `orquestador.atender_voz`.

Cierre (semántica real, validada en vivo): el Ctrl+C de la consola llega TAMBIÉN al
proceso delegado (Windows lo manda a todo el grupo de la consola), así que la tarea
en fondo casi siempre se interrumpe ahí mismo. El asistente AVISA, espera el hilo
(rápido; acotado por el timeout de delegar si el hijo sobreviviera) y ANUNCIA cómo
quedó la tarea antes de cerrarse: cancelación limpia y avisada, no silenciosa.

Uso:  python voz\\asistente.py            (solo voz; mantén F8, Ctrl+C para salir)
      python voz\\asistente.py --ui       (voz + ventana pywebview, Sesión 1)
      config_voz.json: "ui": true         (equivalente al flag, fijado por config)
"""
import argparse
import os
os.environ.setdefault("HO_PROMPT_VERSION", "v2")
import json
import sys
import threading
import time
import statistics
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "ui"))   # ui/ventana, ui/puente

from orquestador import atender_voz, anunciar_pendientes, es_valida, TIMEOUT_RESPUESTA
from fondo import DelegadorFondo
from notificador import notificar, registrar_espera_entrada, cancelar_espera_entrada, PROCESANDO
from stt import STT
from tts import VozTTS
from captura import CapturaPTT
from sonidos import Sonidos

# Cada cuánto vuelve el loop a IDLE (sin presión de hotkey) para drenar anuncios.
INTERVALO_ANUNCIOS = 0.5

CONFIG = Path(__file__).parent / "config_voz.json"


def cargar_config():
    cfg = {"hotkey": "f8", "preroll_s": 0.5, "device": None, "device_salida": None,
           "ui": False}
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
    """Interfaz de voz que consume el orquestador: hablar() y preguntar().

    `preguntar()` es el ÚNICO punto de código que resuelve tanto el gate como la
    clarificación (lo usan `_despachar` y `atender_voz` en orquestador.py). Fase 4
    · S1: además de capturar por PTT, ahora TAMBIÉN escucha una respuesta de la UI
    por el mismo canal (`notificador.registrar_espera_entrada`) — mic y UI compiten;
    la PRIMERA respuesta que llega gana y la otra se descarta sin efecto. La UI no
    tiene una implementación distinta del gate: usa este mismo método.
    """

    def __init__(self, tts, captura, stt):
        self.tts = tts
        self.captura = captura
        self.stt = stt

    def hablar(self, texto):
        print(f"[TTS] {texto}")
        notificar("habla", {"texto": texto})
        self.tts.hablar(texto)

    def preguntar(self, texto):
        """Habla la pregunta y espera una respuesta por PTT+STT O por la UI —
        lo que llegue primero (con timeout). None si nadie respondió a tiempo."""
        self.hablar(texto)

        resuelto = threading.Event()
        caja = {}

        def desde_mic():
            audio = self.captura.capturar_una_orden(timeout=TIMEOUT_RESPUESTA)
            if resuelto.is_set():
                return                              # la UI ya respondió: se descarta
            txt = self.stt.transcribir(audio) if audio is not None else None
            if not resuelto.is_set():
                caja["fuente"] = "voz"
                caja["texto"] = txt
                resuelto.set()

        hilo_mic = threading.Thread(target=desde_mic, name="preguntar-mic", daemon=True)
        hilo_mic.start()

        def desde_ui(texto_ui):
            if not resuelto.is_set():
                caja["fuente"] = "ui"
                caja["texto"] = texto_ui
                resuelto.set()

        token = registrar_espera_entrada(desde_ui)
        try:
            resuelto.wait(timeout=TIMEOUT_RESPUESTA + 2)   # margen sobre el timeout del mic
        finally:
            cancelar_espera_entrada(token)

        if not resuelto.is_set():
            print("[voz] sin respuesta (timeout)")
            return None
        if caja["fuente"] == "voz":
            print(f"[STT respuesta] {caja['texto']!r}")
        else:
            print(f"[UI respuesta] {caja['texto']!r}")
        return caja["texto"] or None


def calentar_motor(clasificar_fn, orden_de_prueba="hola"):
    """E1 (Fase 4 · S1): precarga el modelo de clasificación ANTES de anunciar
    'listo', para que el costo de la carga fría (~78 s en este equipo, medido:
    ollama descarga el modelo tras `keep_alive` sin uso) caiga en el arranque y
    no en la primera orden real de Gabriel. `keep_alive` ya estaba fijado a 60
    min desde la Fase 1 (`router/clasificador.py`); lo que faltaba era FORZAR
    la carga aquí, no solo evitar que se descargue después de la primera orden.
    Devuelve la latencia medida (para reportarla)."""
    print("Precargando el modelo de clasificación (evita la carga fría en la 1a orden)...")
    _, lat = clasificar_fn(orden_de_prueba)
    print(f"  modelo caliente en {lat:.1f} s.")
    return lat


def preparar_dependencias(cfg):
    """Arma stt/tts/captura/fondo/clasificar_fn según la config. Micrófono
    elegido y probado ANTES de cargar nada pesado (igual que antes de S4)."""
    from clasificador import clasificar   # import diferido (router / ollama)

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

    calentar_motor(clasificar_fn)
    return voz, stt, captura, fondo, clasificar_fn


def ejecutar_bucle(voz, stt, captura, fondo, clasificar_fn, cfg):
    """El loop de estados completo (IDLE→CAPTURANDO→PROCESANDO→despacho→IDLE).

    Compartido letra por letra entre consola (`main`, sin ventana) y la UI
    (`ui\\ventana.py`, con ventana): la UI observa vía `notificador.notificar`
    sin cambiar en nada este código. Devuelve la lista de latencias medidas.
    """
    print(f"\n=== Asistente de voz listo. Mantén {cfg['hotkey'].upper()} para hablar. "
          f"Ctrl+C para salir. ===\n")
    voz.hablar("Asistente listo.")
    notificar("idle", {})

    latencias = []
    try:
        while True:
            # IDLE: drenar la cola y hablar los anuncios pendientes ANTES de esperar
            # la hotkey. La espera usa timeout corto para volver aquí periódicamente;
            # así un resultado de fondo se anuncia en segundos, nunca a media orden.
            n = anunciar_pendientes(voz)
            if n:
                print(f"[proactivo] {n} anuncio(s) hablado(s)")
                notificar("idle", {})   # de vuelta a IDLE tras anunciar

            audio = captura.capturar_una_orden(
                timeout=INTERVALO_ANUNCIOS,
                on_inicio=lambda: notificar("capturando", {}))
            if audio is None:                              # sin presión: sigue en IDLE
                continue

            # Ya hay una orden real (se presionó y soltó la hotkey): toma el turno
            # de procesamiento. Solo UNA orden (voz O escrita desde la UI) a la vez;
            # si la UI ya está procesando la suya, esta se avisa y se descarta (no
            # se encola) — igual que "todavía estoy con la tarea anterior" del fondo.
            if not PROCESANDO.acquire(blocking=False):
                voz.hablar("Espera, estoy procesando otra orden.")
                continue
            try:
                t0 = time.time()                           # tecla soltada -> empieza el reloj
                import numpy as _np
                _pico = float(_np.abs(audio).max()) if len(audio) else 0.0
                print(f"\n[captura] {len(audio) / 16000:.1f} s, nivel {_pico:.2f}")
                texto = stt.transcribir(audio)
                print(f"[STT] {texto!r}")
                if not es_valida(texto):
                    voz.hablar("No te entendí, repite por favor.")
                    notificar("idle", {})
                    continue
                print("[procesando la orden con gemma (~10 s)...]")
                atender_voz(texto, texto, clasificar_fn, voz, fondo=fondo)
                lat = time.time() - t0                     # -> fin de la respuesta hablada
                latencias.append(lat)
                print(f"[latencia total] {lat:.1f} s")
                notificar("idle", {})
            finally:
                PROCESANDO.release()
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
    return latencias


def main():
    ap = argparse.ArgumentParser(
        description="Hermano Ojo — asistente de voz push-to-talk (F8).")
    ap.add_argument("--ui", action="store_true",
                    help="abre la ventana pywebview además de la voz "
                         "(equivale a \"ui\": true en config_voz.json)")
    args = ap.parse_args()

    cfg = cargar_config()
    if args.ui:
        cfg["ui"] = True
    voz, stt, captura, fondo, clasificar_fn = preparar_dependencias(cfg)

    if cfg.get("ui"):
        # Con ventana: pywebview toma el hilo principal; el bucle de voz corre
        # en un hilo aparte (arrancado por `ui/ventana.py`) que llama a la MISMA
        # `ejecutar_bucle` de aquí arriba — cero lógica duplicada.
        from ventana import arrancar_con_ventana
        arrancar_con_ventana(voz, stt, captura, fondo, clasificar_fn, cfg)
    else:
        ejecutar_bucle(voz, stt, captura, fondo, clasificar_fn, cfg)


if __name__ == "__main__":
    main()
