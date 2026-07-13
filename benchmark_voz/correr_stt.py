"""Benchmark STT sobre los audios grabados (Fase 3 · Sesión 1).

Motores: faster-whisper tiny/base/small (int8) y Vosk español pequeño.
Mide por audio: WER (normalizado) y latencia; y RAM pico del proceso.

Uso:
    python correr_stt.py              # corre todos los motores (cada uno en subproceso)
    python correr_stt.py fw-small     # corre solo uno (uso interno)

Cada motor escribe resultados/stt_<motor>.json. Al final imprime la tabla.
"""
import json
import sys
import time
import threading
import subprocess
from pathlib import Path

RAIZ = Path(__file__).parent
SET = RAIZ / "set_voz.jsonl"
AUDIOS = RAIZ / "audios"
RES = RAIZ / "resultados"
RES.mkdir(exist_ok=True)
MODELOS = RAIZ / "modelos"

MOTORES = ["fw-tiny", "fw-base", "fw-small", "vosk"]


# --- Normalización y WER ---------------------------------------------------
import re
import unicodedata

def normalizar(texto):
    t = unicodedata.normalize("NFD", (texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")   # sin acentos
    t = re.sub(r"[^\w\s]", " ", t)                                  # sin puntuación
    return re.sub(r"\s+", " ", t).strip()

def wer(ref, hyp):
    import jiwer
    r, h = normalizar(ref), normalizar(hyp)
    if not r:
        return 0.0 if not h else 1.0
    return jiwer.wer(r, h)


# --- Muestreo de RAM pico --------------------------------------------------
class PicoRAM:
    def __init__(self):
        import psutil
        self.proc = psutil.Process()
        self.pico = 0
        self._stop = False

    def _muestrea(self):
        while not self._stop:
            rss = self.proc.memory_info().rss
            if rss > self.pico:
                self.pico = rss
            time.sleep(0.05)

    def __enter__(self):
        self.h = threading.Thread(target=self._muestrea, daemon=True)
        self.h.start()
        return self

    def __exit__(self, *a):
        self._stop = True
        self.h.join(timeout=1)

    @property
    def mb(self):
        return round(self.pico / (1024 * 1024), 1)


# --- Transcriptores --------------------------------------------------------
def transcribir_fw(size, audios):
    from faster_whisper import WhisperModel
    import soundfile as sf
    modelo = WhisperModel(size, device="cpu", compute_type="int8")
    salida = []
    for cid, texto, ruta in audios:
        audio, _ = sf.read(str(ruta), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        t0 = time.time()
        segs, _ = modelo.transcribe(audio, language="es", beam_size=1)  # greedy (realtime)
        hyp = " ".join(s.text for s in segs).strip()
        lat = time.time() - t0
        salida.append({"id": cid, "ref": texto, "hyp": hyp, "wer": round(wer(texto, hyp), 3),
                       "lat": round(lat, 2)})
    return salida

def transcribir_vosk(audios):
    from vosk import Model, KaldiRecognizer
    import soundfile as sf
    ruta_modelo = next(MODELOS.glob("vosk-model-*es*"), None)
    modelo = Model(str(ruta_modelo))
    salida = []
    for cid, texto, ruta in audios:
        audio, sr = sf.read(str(ruta), dtype="int16")
        if audio.ndim > 1:
            audio = audio[:, 0]
        rec = KaldiRecognizer(modelo, sr)
        t0 = time.time()
        rec.AcceptWaveform(audio.tobytes())
        hyp = json.loads(rec.FinalResult()).get("text", "")
        lat = time.time() - t0
        salida.append({"id": cid, "ref": texto, "hyp": hyp, "wer": round(wer(texto, hyp), 3),
                       "lat": round(lat, 2)})
    return salida


def pctl(xs, p):
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100
    f = int(k)
    return round(xs[f] + (xs[min(f + 1, len(xs) - 1)] - xs[f]) * (k - f), 2)


def correr_motor(motor):
    casos = [json.loads(l) for l in SET.read_text(encoding="utf-8").splitlines() if l.strip()]
    audios = [(c["id"], c["texto"], AUDIOS / f"orden_{c['id']:02d}.wav") for c in casos]
    audios = [a for a in audios if a[2].exists()]
    if not audios:
        print(f"[{motor}] NO hay audios en {AUDIOS} — graba primero con grabar_set.py")
        sys.exit(2)

    with PicoRAM() as ram:
        if motor.startswith("fw-"):
            filas = transcribir_fw(motor.split("-")[1], audios)
        elif motor == "vosk":
            filas = transcribir_vosk(audios)
        else:
            print("motor desconocido:", motor); sys.exit(2)
    lats = [f["lat"] for f in filas]
    wers = [f["wer"] for f in filas]
    resumen = {
        "motor": motor, "n": len(filas),
        "wer_medio": round(sum(wers) / len(wers), 3),
        "p50": pctl(lats, 50), "p90": pctl(lats, 90),
        "ram_mb": ram.mb, "filas": filas,
    }
    (RES / f"stt_{motor}.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    print(f"[{motor}] WER={resumen['wer_medio']:.3f} p50={resumen['p50']}s "
          f"p90={resumen['p90']}s RAM={resumen['ram_mb']}MB (n={resumen['n']})")
    return resumen


def tabla():
    print("\n=== TABLA STT ===")
    print(f"{'motor':10} {'WER':>6} {'p50(s)':>8} {'p90(s)':>8} {'RAM(MB)':>9}")
    for m in MOTORES:
        p = RES / f"stt_{m}.json"
        if not p.exists():
            print(f"{m:10} (sin resultados)"); continue
        r = json.loads(p.read_text(encoding="utf-8"))
        print(f"{m:10} {r['wer_medio']:>6.3f} {r['p50']:>8} {r['p90']:>8} {r['ram_mb']:>9}")


def main():
    if len(sys.argv) > 1:
        correr_motor(sys.argv[1])
        return
    # sin argumento: cada motor en su propio subproceso (RAM aislada)
    for m in MOTORES:
        print(f"\n--- corriendo {m} ---")
        r = subprocess.run([sys.executable, __file__, m])
        if r.returncode not in (0,):
            print(f"[{m}] terminó con código {r.returncode}")
    tabla()


if __name__ == "__main__":
    main()
