"""Ejecutor de file_ops en Python puro (Fase 2, Sesión 1).

Ejecuta acciones simples de archivos DENTRO de la lista blanca (`config`).
Sin LLM, sin Claude Code, sin permisos de administrador. Cada acción:
  - resuelve y valida toda ruta contra la lista blanca ANTES de tocar disco;
  - devuelve un `Resultado` estructurado — NUNCA lanza para condiciones
    esperadas (fuera de la lista blanca, acción no reconocida, precondición
    faltante): esas se devuelven como `estado="rechazada"`, sin ejecutar.

Contrato con el CLI:
  - `borrar` es destructivo y SOLO se ejecuta con `confirmado=True` (que el CLI
    activa tras el gate). Sin esa marca se rechaza — defensa en profundidad.
  - `intent != file_op` -> rechazada (esta sesión solo ejecuta file_op).

Limitación conocida (MVP): `target`/`destination` se tratan como rutas
relativas al sandbox (o alias de su raíz). No hay resolución semántica de
descripciones en lenguaje natural ("la carpeta de fotos viejas"): eso es una
mejora futura, no de esta sesión.
"""
from dataclasses import dataclass, field
from pathlib import Path
import shutil

from schema import Clasificacion
from config import resolver_y_validar, RutaNoPermitida, SANDBOX, DIRECTORIOS_PERMITIDOS


@dataclass
class Resultado:
    ok: bool
    estado: str                       # 'ejecutada' | 'rechazada'
    mensaje: str
    detalles: dict = field(default_factory=dict)


# Aliases del propio sandbox: si el target los nombra, la acción opera sobre la
# raíz permitida (base), no sobre un subpath inexistente 'base/sandbox'.
_ALIAS_RAIZ = {
    "", "sandbox", "mi sandbox", "la sandbox", "carpeta sandbox",
    "mi carpeta sandbox", "la carpeta sandbox", "carpeta de sandbox",
    "todo", "todo lo de la sandbox", "todo el sandbox", "todo el contenido",
    "aqui", "aca", "esta carpeta", "el directorio actual",
    # El sandbox ES el área de trabajo/pruebas del usuario: estos lo nombran.
    "carpeta de pruebas", "mi carpeta de pruebas", "la carpeta de pruebas",
    "carpeta de prueba", "pruebas",
}


def _norm(s) -> str:
    return " ".join(s.lower().split()) if s else ""


def _resolver_objetivo(param, base, permitidos) -> Path:
    """Resuelve el target de una acción de directorio: alias de la raíz -> base;
    cualquier otra cosa -> ruta relativa a base (validada)."""
    if _norm(param) in _ALIAS_RAIZ:
        return resolver_y_validar(base, base=base, permitidos=permitidos)
    return resolver_y_validar(param, base=base, permitidos=permitidos)


# --- Acciones del MVP -------------------------------------------------------

def crear_archivo(nombre, contenido, base, permitidos, destino=None) -> Resultado:
    if not nombre:
        return Resultado(False, "rechazada", "Falta el nombre del archivo a crear.")
    if destino:
        # `destino` es la subcarpeta destino (alias de raíz o ruta relativa al
        # sandbox); el archivo se crea ahí. Se valida contra la lista blanca.
        dir_destino = _resolver_objetivo(destino, base, permitidos)
        ruta = resolver_y_validar(Path(nombre).name, base=dir_destino, permitidos=permitidos)
    else:
        ruta = resolver_y_validar(nombre, base, permitidos)
    if ruta.exists():
        return Resultado(False, "rechazada",
                         f"'{ruta.name}' ya existe; usa sobrescribir para reemplazarlo.")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido or "", encoding="utf-8")
    return Resultado(True, "ejecutada", f"Archivo creado: {ruta}", {"ruta": str(ruta)})


def listar(directorio, base, permitidos) -> Resultado:
    ruta = _resolver_objetivo(directorio, base, permitidos)
    if not ruta.exists():
        return Resultado(False, "rechazada", f"No existe: {ruta}")
    if not ruta.is_dir():
        return Resultado(False, "rechazada", f"No es un directorio: {ruta}")
    entradas = sorted(p.name + ("/" if p.is_dir() else "") for p in ruta.iterdir())
    return Resultado(True, "ejecutada", f"{len(entradas)} entradas en {ruta}",
                     {"entradas": entradas})


def mover(origen, destino, base, permitidos) -> Resultado:
    if not origen or not destino:
        return Resultado(False, "rechazada", "Mover requiere origen y destino.")
    o = resolver_y_validar(origen, base, permitidos)
    if not o.exists():
        return Resultado(False, "rechazada", f"No existe el origen: {o}")
    d = resolver_y_validar(destino, base, permitidos)
    destino_final = d / o.name if d.is_dir() else d
    shutil.move(str(o), str(destino_final))
    return Resultado(True, "ejecutada", f"Movido: {o} -> {destino_final}",
                     {"origen": str(o), "destino": str(destino_final)})


def copiar(origen, destino, base, permitidos) -> Resultado:
    if not origen or not destino:
        return Resultado(False, "rechazada", "Copiar requiere origen y destino.")
    o = resolver_y_validar(origen, base, permitidos)
    if not o.exists():
        return Resultado(False, "rechazada", f"No existe el origen: {o}")
    d = resolver_y_validar(destino, base, permitidos)
    destino_final = d / o.name if d.is_dir() else d
    if o.is_dir():
        shutil.copytree(str(o), str(destino_final))
    else:
        shutil.copy2(str(o), str(destino_final))
    return Resultado(True, "ejecutada", f"Copiado: {o} -> {destino_final}",
                     {"origen": str(o), "destino": str(destino_final)})


def renombrar(origen, nuevo_nombre, base, permitidos) -> Resultado:
    if not origen or not nuevo_nombre:
        return Resultado(False, "rechazada", "Renombrar requiere origen y nuevo nombre.")
    o = resolver_y_validar(origen, base, permitidos)
    if not o.exists():
        return Resultado(False, "rechazada", f"No existe: {o}")
    # Solo el nombre final del nuevo, para no reubicar por accidente vía la ruta.
    destino = resolver_y_validar(o.parent / Path(nuevo_nombre).name, base, permitidos)
    if destino.exists():
        return Resultado(False, "rechazada", f"Ya existe el destino: {destino.name}")
    o.rename(destino)
    return Resultado(True, "ejecutada", f"Renombrado: {o.name} -> {destino.name}",
                     {"origen": str(o), "destino": str(destino)})


def organizar_por_tipo(directorio, base, permitidos) -> Resultado:
    ruta = _resolver_objetivo(directorio, base, permitidos)
    if not ruta.is_dir():
        return Resultado(False, "rechazada", f"No es un directorio: {ruta}")
    movidos = {}
    for hijo in list(ruta.iterdir()):
        if hijo.is_dir():
            continue                                  # no recursa ni mueve subcarpetas
        ext = hijo.suffix.lower().lstrip(".") or "sin_extension"
        destino_dir = ruta / ext
        destino_dir.mkdir(exist_ok=True)
        shutil.move(str(hijo), str(destino_dir / hijo.name))
        movidos[ext] = movidos.get(ext, 0) + 1
    total = sum(movidos.values())
    return Resultado(True, "ejecutada",
                     f"Organizados {total} archivos en {len(movidos)} tipos en {ruta}",
                     {"por_tipo": movidos})


def borrar(objetivo, base, permitidos, confirmado) -> Resultado:
    if not confirmado:
        return Resultado(False, "rechazada",
                         "El borrado requiere confirmación explícita (gate). No se ejecuta.")
    ruta = _resolver_objetivo(objetivo, base, permitidos)
    raices = [Path(p).resolve() for p in permitidos]
    if ruta in raices:
        # Nunca borrar la raíz permitida: se vacía su contenido.
        borrados = 0
        for hijo in list(ruta.iterdir()):
            shutil.rmtree(hijo) if hijo.is_dir() else hijo.unlink()
            borrados += 1
        return Resultado(True, "ejecutada", f"Vaciado {ruta} ({borrados} elementos)",
                         {"vaciados": borrados, "ruta": str(ruta)})
    if not ruta.exists():
        return Resultado(False, "rechazada", f"No existe: {ruta}")
    shutil.rmtree(ruta) if ruta.is_dir() else ruta.unlink()
    return Resultado(True, "ejecutada", f"Borrado: {ruta}", {"ruta": str(ruta)})


# --- Despacho ---------------------------------------------------------------

# Sinónimos -> acción canónica del ejecutor. El modelo (prompt v2) usa verbos
# canónicos, pero aceptamos variantes por robustez.
_ACCIONES = {
    "crear": "crear", "crea": "crear", "nuevo": "crear",
    "listar": "listar", "lista": "listar", "mostrar": "listar", "ver": "listar",
    "buscar": "listar", "contar": "listar",
    "mover": "mover", "mueve": "mover",
    "copiar": "copiar", "copia": "copiar",
    "renombrar": "renombrar", "renombra": "renombrar",
    "organizar": "organizar", "organiza": "organizar",
    "ordenar": "organizar", "ordena": "organizar", "clasificar": "organizar",
    "borrar": "borrar", "borra": "borrar", "eliminar": "borrar", "elimina": "borrar",
    "vaciar": "borrar", "vacia": "borrar", "sobrescribir": "borrar",
}


def ejecutar(clas: Clasificacion, base=None, permitidos=None, confirmado=False) -> Resultado:
    """Despacha una Clasificación post-capa a la acción de file_op correspondiente.

    `confirmado=True` solo debe pasarlo el CLI tras un gate confirmado; habilita
    las acciones destructivas (borrar). Cualquier condición esperada que impida
    ejecutar se devuelve como estado='rechazada' (nunca lanza).
    """
    base = base if base is not None else SANDBOX
    permitidos = permitidos if permitidos is not None else DIRECTORIOS_PERMITIDOS

    if clas.intent != "file_op":
        return Resultado(False, "rechazada",
                         f"Intent '{clas.intent}' no ejecutable en esta sesión (solo file_op).")

    canonica = _ACCIONES.get((clas.action or "").strip().lower())
    if canonica is None:
        return Resultado(False, "rechazada",
                         f"Acción '{clas.action}' no reconocida; no se ejecuta.")

    p = clas.params
    try:
        if canonica == "crear":
            return crear_archivo(p.target, p.content, base, permitidos, p.destination)
        if canonica == "listar":
            return listar(p.target, base, permitidos)
        if canonica == "mover":
            return mover(p.target, p.destination, base, permitidos)
        if canonica == "copiar":
            return copiar(p.target, p.destination, base, permitidos)
        if canonica == "renombrar":
            return renombrar(p.target, p.destination or p.content, base, permitidos)
        if canonica == "organizar":
            return organizar_por_tipo(p.target, base, permitidos)
        if canonica == "borrar":
            return borrar(p.target, base, permitidos, confirmado)
    except RutaNoPermitida as e:
        return Resultado(False, "rechazada", str(e))
    except OSError as e:
        return Resultado(False, "rechazada", f"Error del sistema de archivos: {e}")

    # Inalcanzable: _ACCIONES solo mapea a ramas cubiertas arriba.
    return Resultado(False, "rechazada", f"Acción '{clas.action}' sin implementación.")
