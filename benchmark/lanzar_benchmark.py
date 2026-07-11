"""Lanza correr.py como proceso desacoplado (sobrevive al cierre de esta sesión)."""
import os
import subprocess
import sys

MODELO = sys.argv[1] if len(sys.argv) > 1 else "qwen3:4b"
PYTHON = r"C:\Users\gabri\AppData\Local\Programs\Python\Python312\python.exe"
BENCH = r"C:\Proyectos\hermano-ojo\benchmark"
LOG = os.path.join(BENCH, "resultados", "corrida_en_vivo.log")

DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000

log = open(LOG, "w", encoding="utf-8")
p = subprocess.Popen(
    [PYTHON, "-u", "correr.py", MODELO],
    cwd=BENCH,
    stdout=log,
    stderr=subprocess.STDOUT,
    env={**os.environ, "PYTHONUTF8": "1"},
    creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
)
print(f"Lanzado PID {p.pid}")
print(f"Log: {LOG}")
