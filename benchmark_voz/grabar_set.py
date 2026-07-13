"""Graba las 20 órdenes del set de voz, una por una (Fase 3 · Sesión 1).

Flujo por orden: muestra el texto -> Enter para empezar a grabar -> hablas ->
Enter para parar -> guarda WAV 16 kHz mono en audios/orden_NN.wav.

Uso:
    python grabar_set.py

Consejos:
  - Habla natural, como le hablarías al asistente. No leas robótico.
  - Micrófono integrado de la laptop (elige el dispositivo al inicio).
  - Si una toma no te gustó, al final de cada orden puedes repetirla.
"""
import json
import sys
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

RAIZ = Path(__file__).parent
SET = RAIZ / "set_voz.jsonl"
AUDIOS = RAIZ / "audios"
AUDIOS.mkdir(exist_ok=True)
SR = 16000   # faster-whisper / vosk quieren 16 kHz mono


def elegir_dispositivo():
    print("\n=== Dispositivos de entrada disponibles ===")
    entradas = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            entradas.append(i)
            print(f"  [{i}] {d['name']}  ({int(d['default_samplerate'])} Hz)")
    print("\nElige el número del micrófono integrado de la laptop")
    resp = input("(Enter = dispositivo por defecto del sistema): ").strip()
    if not resp:
        return None
    try:
        idx = int(resp)
        if idx in entradas:
            return idx
    except ValueError:
        pass
    print("  -> no válido, uso el por defecto.")
    return None


def grabar_una(dispositivo):
    """Graba hasta que el usuario presione Enter. Devuelve np.float32 mono 16 kHz."""
    frames = []

    def callback(indata, n, t, status):
        frames.append(indata.copy())

    with sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                        device=dispositivo, callback=callback):
        input("   ▶ grabando... (Enter para PARAR) ")
    if not frames:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(frames, axis=0).reshape(-1)


def main():
    casos = [json.loads(l) for l in SET.read_text(encoding="utf-8").splitlines() if l.strip()]
    dispositivo = elegir_dispositivo()

    print("\n" + "=" * 66)
    print("Vas a grabar 20 órdenes. Para cada una: Enter para grabar, hablas,")
    print("Enter para parar. Luego eliges si la guardas o repites.")
    print("=" * 66)

    for c in casos:
        destino = AUDIOS / f"orden_{c['id']:02d}.wav"
        while True:
            print("\n" + "-" * 66)
            print(f"  Orden {c['id']}/20:")
            print(f"    «{c['texto']}»")
            if destino.exists():
                r = input("   (ya existe grabación) Enter=regrabar, s=saltar: ").strip().lower()
                if r == "s":
                    break
            input("   Enter para EMPEZAR a grabar... ")
            audio = grabar_una(dispositivo)
            dur = len(audio) / SR
            if dur < 0.3:
                print(f"   ⚠ muy corto ({dur:.1f}s), regrabemos.")
                continue
            sf.write(destino, audio, SR, subtype="PCM_16")
            print(f"   ✓ guardado {destino.name} ({dur:.1f}s)")
            r = input("   Enter=siguiente, r=repetir esta orden: ").strip().lower()
            if r != "r":
                break

    print("\n" + "=" * 66)
    grabados = sorted(AUDIOS.glob("orden_*.wav"))
    print(f"Listo. {len(grabados)}/20 audios en {AUDIOS}")
    if len(grabados) < 20:
        faltan = [c["id"] for c in casos if not (AUDIOS / f"orden_{c['id']:02d}.wav").exists()]
        print(f"Faltan: {faltan} — vuelve a correr el script para completarlas.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrumpido. Los audios ya guardados se conservan.")
        sys.exit(0)
