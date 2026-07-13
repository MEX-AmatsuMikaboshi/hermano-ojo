"""Benchmark TTS (Fase 3 · Sesión 1).

Motores: Piper (es_MX), Kokoro (es), SAPI/Sabina es-MX (línea base). Sintetiza 3
frases típicas de respuesta, mide latencia de generación (con warmup) y guarda los
WAV en tts_out/ para que Gabriel los escuche y califique 1-5.

Uso:  python correr_tts.py
"""
import json
import time
import wave
from pathlib import Path

RAIZ = Path(__file__).parent
OUT = RAIZ / "tts_out"
OUT.mkdir(exist_ok=True)
RES = RAIZ / "resultados"
RES.mkdir(exist_ok=True)
MODELOS = RAIZ / "modelos"

FRASES = [
    "Listo, organicé tu carpeta de pruebas",
    "Esta orden es destructiva, ¿confirmas?",
    "Terminó la tarea que dejaste corriendo",
]


def dur_wav(path):
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() / w.getframerate(), 2)


# --- Piper -----------------------------------------------------------------
def gen_piper():
    from piper import PiperVoice
    voz = PiperVoice.load(str(MODELOS / "es_MX-ald-medium.onnx"))
    def sintetiza(texto, destino):
        with wave.open(str(destino), "wb") as wf:
            voz.synthesize_wav(texto, wf)
    return sintetiza


# --- Kokoro ----------------------------------------------------------------
def gen_kokoro():
    import warnings; warnings.filterwarnings("ignore")
    from kokoro import KPipeline
    import soundfile as sf
    import numpy as np
    pipe = KPipeline(lang_code="e")   # español
    def sintetiza(texto, destino):
        trozos = [audio for _, _, audio in pipe(texto, voice="ef_dora")]
        audio = np.concatenate(trozos) if trozos else np.zeros(1, dtype="float32")
        sf.write(str(destino), audio, 24000)
    return sintetiza


# --- SAPI / Sabina (es-MX) — línea base ------------------------------------
def gen_sapi():
    import pyttsx3
    def sintetiza(texto, destino):
        eng = pyttsx3.init()   # motor fresco por llamada (evita estado pegado)
        for v in eng.getProperty("voices"):
            if "SABINA" in v.id.upper() or "ES-MX" in v.id.upper():
                eng.setProperty("voice", v.id)
                break
        eng.save_to_file(texto, str(destino))
        eng.runAndWait()
    return sintetiza


MOTORES = {"piper": gen_piper, "kokoro": gen_kokoro, "sapi": gen_sapi}


def main():
    tabla = {}
    for nombre, constructor in MOTORES.items():
        print(f"\n=== {nombre} ===")
        try:
            sintetiza = constructor()
        except Exception as e:
            print(f"  FALLO al cargar {nombre}: {type(e).__name__}: {e}")
            tabla[nombre] = {"error": f"{type(e).__name__}: {e}"}
            continue
        # warmup (carga perezosa de modelo/voz) fuera de la medición
        try:
            sintetiza("hola", OUT / f"_warmup_{nombre}.wav")
        except Exception as e:
            print(f"  FALLO en warmup {nombre}: {type(e).__name__}: {e}")
            tabla[nombre] = {"error": f"warmup: {type(e).__name__}: {e}"}
            continue

        filas = []
        for i, frase in enumerate(FRASES, 1):
            destino = OUT / f"{nombre}_frase{i}.wav"
            t0 = time.time()
            sintetiza(frase, destino)
            lat = round(time.time() - t0, 2)
            d = dur_wav(destino)
            rtf = round(lat / d, 2) if d else None
            filas.append({"frase": i, "lat_s": lat, "audio_s": d, "rtf": rtf,
                          "wav": destino.name})
            print(f"  frase{i}: gen={lat}s audio={d}s rtf={rtf}x -> {destino.name}")
        tabla[nombre] = {"filas": filas,
                         "lat_media": round(sum(f["lat_s"] for f in filas) / len(filas), 2)}

    (RES / "tts.json").write_text(json.dumps(tabla, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== TABLA TTS (latencia de generación) ===")
    print(f"{'motor':8} {'lat.media(s)':>13} {'frases (gen/audio/rtf)'}")
    for m, d in tabla.items():
        if "error" in d:
            print(f"{m:8} ERROR: {d['error']}"); continue
        det = "  ".join(f"f{f['frase']}:{f['lat_s']}/{f['audio_s']}/{f['rtf']}x" for f in d["filas"])
        print(f"{m:8} {d['lat_media']:>13} {det}")
    print(f"\nWAV en {OUT} — escúchalos y califica cada motor 1-5.")


if __name__ == "__main__":
    main()
