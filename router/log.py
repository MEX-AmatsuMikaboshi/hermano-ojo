"""Registro append-only en JSONL de TODA orden procesada (historial.jsonl).

Una línea JSON por orden: timestamp, texto original, clasificación final
post-capa, estado del despacho y resultado o error. Append-only: nunca
reescribe ni borra líneas previas.

Estados posibles (contrato con el CLI y la capa de voz):
  ejecutada | gateada-confirmada | gateada-cancelada | rechazada | clarificación
  | clarificación-sin-resolver | delegada-ejecutada | delegada-error | no-soportada
  | delegada-en-fondo | delegada-rechazada-ocupado | anuncio        (Fase 3 · S3)
"""
import json
from datetime import datetime
from pathlib import Path

from config import HISTORIAL


def registrar(texto, clasificacion_final, estado,
              resultado=None, error=None, ruta=None, extra=None) -> dict:
    """Añade una entrada al historial y devuelve el dict registrado.

    `ruta` permite dirigir el log a otro archivo (tests). `clasificacion_final`
    puede ser un modelo pydantic (se serializa) o ya un dict. `extra` es un dict
    opcional cuyos campos se fusionan en la entrada (contexto de clarificación,
    detalles de delegación, etc.).
    """
    if hasattr(clasificacion_final, "model_dump"):
        clas = clasificacion_final.model_dump()
    else:
        clas = clasificacion_final

    entrada = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "texto": texto,
        "clasificacion": clas,
        "estado": estado,
        "resultado": resultado,
        "error": error,
    }
    if extra:
        entrada.update(extra)
    destino = Path(ruta) if ruta else HISTORIAL
    with open(destino, "a", encoding="utf-8") as f:
        f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return entrada
