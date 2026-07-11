import os
import time
from pathlib import Path
import ollama
from schema import Clasificacion

# Versión de prompt seleccionable por entorno (default v1); ruta relativa a ESTE archivo
PROMPT_VERSION = os.environ.get("HO_PROMPT_VERSION", "v1")
PROMPT = (Path(__file__).parent.parent / "prompts" / f"clasificador_{PROMPT_VERSION}.md").read_text(encoding="utf-8")

def clasificar(comando: str, modelo: str = "qwen3:4b") -> tuple[Clasificacion, float]:
    inicio = time.time()
    resp = ollama.chat(
        model=modelo,
        messages=[
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": comando},
        ],
        format=Clasificacion.model_json_schema(),  # fuerza la estructura del JSON
        options={
            "temperature": 0,           # misma entrada -> misma salida
            "num_predict": 512,         # tope anti-desbocado (caso #6 de llama: 116K chars)
        },
        keep_alive="60m",
    )
    latencia = time.time() - inicio
    return Clasificacion.model_validate_json(resp["message"]["content"]), latencia