"""Configuración del ejecutor: lista blanca de directorios permitidos.

Regla de seguridad (Fase 2): NINGÚN file_op se ejecuta fuera de estos
directorios. Toda ruta se resuelve a absoluta con `pathlib.resolve()` (que
normaliza '..' y symlinks) y se valida ANTES de tocar disco. La lista arranca
con un ÚNICO directorio: el sandbox del proyecto. Ampliarla es una decisión
explícita del usuario (fuera del alcance de esta sesión).
"""
from pathlib import Path

# Raíz del proyecto = carpeta padre de router/.
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

# Sandbox: ÚNICO directorio permitido inicialmente.
SANDBOX = (RAIZ_PROYECTO / "sandbox").resolve()

# Lista blanca de directorios donde el ejecutor puede actuar.
DIRECTORIOS_PERMITIDOS = [SANDBOX]

# Historial append-only (JSONL) de toda orden procesada.
HISTORIAL = RAIZ_PROYECTO / "historial.jsonl"


class RutaNoPermitida(Exception):
    """Se intentó actuar sobre una ruta fuera de la lista blanca."""


def asegurar_directorios(permitidos=None) -> None:
    """Crea los directorios permitidos si no existen (nunca borra nada)."""
    for d in (permitidos or DIRECTORIOS_PERMITIDOS):
        Path(d).mkdir(parents=True, exist_ok=True)


def resolver_y_validar(ruta, base=None, permitidos=None) -> Path:
    """Resuelve `ruta` a absoluta y verifica que caiga dentro de algún
    directorio permitido. Devuelve la ruta resuelta o levanta `RutaNoPermitida`.

    - `base`: directorio contra el que se resuelven rutas relativas (por
      defecto, el primer permitido).
    - Normaliza con `resolve()` ANTES de validar: '..' y separadores quedan
      colapsados, así que 'sandbox/../secreto.txt' NO escapa de la lista blanca.
    """
    permitidos = [Path(p).resolve() for p in (permitidos or DIRECTORIOS_PERMITIDOS)]
    base = Path(base).resolve() if base is not None else permitidos[0]

    p = Path(ruta)
    if not p.is_absolute():
        p = base / p
    p = p.resolve()

    for permitido in permitidos:
        if p == permitido or p.is_relative_to(permitido):
            return p
    raise RutaNoPermitida(
        f"La ruta '{p}' está fuera de la lista blanca "
        f"({', '.join(str(x) for x in permitidos)}). No se ejecuta."
    )
