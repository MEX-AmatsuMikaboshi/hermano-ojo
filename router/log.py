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
import threading
from datetime import datetime
from pathlib import Path

from config import HISTORIAL

# Fase 4 · S1 (hallazgo real, no introducido esta sesión): con la delegación
# asíncrona (Fase 3 · S3), el hilo principal y el hilo de fondo pueden llamar a
# `registrar()` casi al mismo tiempo sobre el MISMO archivo. Dos `open(...,"a")`
# independientes escribiendo concurrentemente pueden entrelazar bytes en
# Windows y corromper una línea JSON (visto en la validación: ~1 de cada 10
# corridas de test_eventos.py rompía con `JSONDecodeError: Extra data`). Un
# lock de proceso basta: todas las escrituras vienen de este mismo intérprete.
_lock_escritura = threading.Lock()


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
    with _lock_escritura:
        with open(destino, "a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return entrada
