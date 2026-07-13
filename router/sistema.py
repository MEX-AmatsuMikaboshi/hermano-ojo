"""Ejecutor `system` acotado (Fase 2 · Sesión 3).

Alcance DECIDIDO: SOLO abrir aplicaciones de la lista blanca (`config`). Cualquier
otra acción system (volumen, brillo, apagar) se difiere a Fase 5 y se responde con
estado `no-soportada` — sin ejecutar y sin delegar.

Reglas:
  - App fuera de la lista blanca -> RECHAZADA (mismo trato que ruta fuera del sandbox).
  - Lanzamiento DESACOPLADO: el CLI no espera a que la app cierre (Popen +
    DETACHED_PROCESS). Sin `shell=True`. Sin permisos de administrador.

Reutiliza el `Resultado` del ejecutor de archivos para un contrato uniforme.
"""
import subprocess

from config import resolver_app, AppNoPermitida
from ejecutor import Resultado

# Acciones system que significan "abrir/lanzar una app".
_ACCIONES_ABRIR = {"abrir", "abre", "lanzar", "lanza", "ejecutar", "ejecuta", "iniciar", "inicia"}

# Lanzamiento desacoplado en Windows: el proceso sobrevive y NO bloquea al CLI.
_DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
_NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)


def abrir_app(nombre, lanzador=None) -> Resultado:
    """Abre una app de la lista blanca sin bloquear el CLI. `lanzador` inyectable
    (tests) — por defecto `subprocess.Popen` desacoplado, sin shell."""
    try:
        ejecutable = resolver_app(nombre)
    except AppNoPermitida as e:
        return Resultado(False, "rechazada", str(e))

    if lanzador is None:
        def lanzador(exe):
            # Sin shell=True; desacoplado para que el CLI no espere.
            return subprocess.Popen([exe], creationflags=_DETACHED | _NEW_GROUP,
                                    close_fds=True)
    try:
        lanzador(ejecutable)
    except OSError as e:
        return Resultado(False, "rechazada", f"No se pudo abrir '{nombre}': {e}")
    return Resultado(True, "ejecutada", f"App abierta: {nombre} ({ejecutable})",
                     {"app": nombre, "ejecutable": ejecutable})


def ejecutar_system(clas, lanzador=None) -> Resultado:
    """Despacha una Clasificación post-capa con intent=system.

    Solo "abrir app" está soportado; cualquier otra acción -> estado 'no-soportada'.
    """
    accion = (clas.action or "").strip().lower()
    if accion in _ACCIONES_ABRIR:
        return abrir_app(clas.params.target, lanzador=lanzador)
    return Resultado(False, "no-soportada",
                     f"Acción system '{clas.action}' no soportada aún "
                     f"(esta fase solo abre apps; el resto llega en Fase 5).")
