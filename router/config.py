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


# --- Aplicaciones permitidas (Objetivo A, Fase 2 · Sesión 3) ----------------
# Lista blanca de apps que el ejecutor `system` puede abrir. Mapeo alias (lo que
# dice el usuario) -> ejecutable. Solo "abrir app"; el resto de acciones system
# (volumen, brillo, apagar) queda diferido a Fase 5. Ampliar aquí con apps reales.
APLICACIONES_PERMITIDAS = {
    "bloc de notas": "notepad.exe",
    "blocdenotas": "notepad.exe",
    "notepad": "notepad.exe",
    "calculadora": "calc.exe",
    "calc": "calc.exe",
    "explorador": "explorer.exe",
    "explorador de archivos": "explorer.exe",
    "explorer": "explorer.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
}

# Artículos/muletillas iniciales a quitar del alias ("abre el bloc de notas").
_ARTICULOS_APP = ("el ", "la ", "los ", "las ", "mi ", "un ", "una ")

# --- Matching difuso de apps (Fase 3 · Sesión 3) -----------------------------
# El STT confunde nombres de apps ("bloc"->"blog"). Dos remedios, SIEMPRE hacia
# la lista blanca (jamás abren una app fuera de ella):
#   1. ALIAS_FONETICOS: errores comunes de STT -> alias canónico YA permitido.
#   2. difflib con umbral CONSERVADOR contra los alias conocidos; en la duda,
#      se rechaza igual que siempre.
ALIAS_FONETICOS = {
    "blog de notas": "bloc de notas",
    "block de notas": "bloc de notas",
    "bloque de notas": "bloc de notas",
    "vlog de notas": "bloc de notas",
    "bloc de nota": "bloc de notas",
    "note pad": "notepad",
    "calculador": "calculadora",
    "la calculadora": "calculadora",
    "explorer de archivos": "explorador de archivos",
    "pain": "paint",
    "paint de windows": "paint",
}

# Umbral de similitud (difflib.SequenceMatcher.ratio). 0.85 es conservador:
# 'notepat'->notepad (0.857) pasa; 'wordpad' vs notepad (0.57) o 'notion' (0.46)
# quedan lejos y se rechazan.
UMBRAL_DIFUSO = 0.85


class AppNoPermitida(Exception):
    """Se intentó abrir una app fuera de la lista blanca de aplicaciones."""


def _normalizar_alias(nombre) -> str:
    """minúsculas, sin acentos, espacios colapsados (mismo criterio que la voz)."""
    import unicodedata
    t = unicodedata.normalize("NFD", (nombre or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(t.split())


def _sin_articulo(clave) -> str:
    for art in _ARTICULOS_APP:
        if clave.startswith(art):
            return clave[len(art):]
    return clave


def _alias_a_exe(alias):
    """Ejecutable para un alias conocido (directo o fonético); None si no lo es."""
    if alias in APLICACIONES_PERMITIDAS:
        return APLICACIONES_PERMITIDAS[alias]
    if alias in ALIAS_FONETICOS:
        return APLICACIONES_PERMITIDAS[ALIAS_FONETICOS[alias]]
    return None


def resolver_app(nombre) -> str:
    """Devuelve el ejecutable para un alias de app, o levanta `AppNoPermitida`.

    Orden de resolución (Fase 3 · S3): exacto -> sin artículo -> alias fonético
    -> matching difuso (difflib, umbral conservador) contra los alias conocidos.
    El difuso solo puede mapear HACIA la lista blanca: los candidatos SON sus
    alias. Sin coincidencia clara -> rechazo, jamás se adivina.
    """
    import difflib
    clave = _normalizar_alias(nombre)
    variantes = (clave, _sin_articulo(clave))

    for v in variantes:                      # exacto (directo o fonético)
        exe = _alias_a_exe(v)
        if exe:
            return exe

    candidatos = list(APLICACIONES_PERMITIDAS) + list(ALIAS_FONETICOS)
    for v in variantes:                      # difuso, umbral conservador
        if not v:
            continue
        m = difflib.get_close_matches(v, candidatos, n=1, cutoff=UMBRAL_DIFUSO)
        if m:
            return _alias_a_exe(m[0])

    raise AppNoPermitida(
        f"La app '{nombre}' no está en la lista blanca de aplicaciones. No se abre."
    )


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
