"""Delegación asíncrona en fondo (Fase 3 · Sesión 3).

`DelegadorFondo` corre delegaciones a Claude Code en un hilo aparte, UNA a la
vez (concurrencia acotada por decisión del brief):

  - `lanzar()` devuelve True si arrancó; False si ya hay una en curso — el
    caller lo dice por TTS ("todavía estoy con la anterior") y NO encola trabajo.
  - Al terminar, el hilo registra el estado real en historial.jsonl
    (delegada-ejecutada / delegada-error, con `en_fondo: true`) y publica
    `tarea_terminada` / `tarea_fallida` en la cola de eventos; el anuncio se
    habla cuando el asistente vuelve a IDLE.
  - Si el delegado intenta salir del sandbox o usar red, el callback de permisos
    DENIEGA como siempre (la política NO cambia) y ADEMÁS publica
    `acceso_denegado_delegado` vía el hook `al_denegar` de `delegado.delegar`.
  - Cierre limpio = ESPERAR: `esperar()` hace join del hilo. Se eligió esperar y
    no cancelar por ser lo más simple y no dejar trabajo a medias; la espera es
    finita porque `delegar()` ya está acotado por su timeout (180 s). El hilo es
    daemon como red de seguridad (un kill duro no deja el proceso colgado).

Las órdenes locales (file_op/system) del loop principal siguen ejecutándose
mientras el delegado trabaja: solo la delegación está acotada a una.
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))

from eventos import publicar
from log import registrar
from delegado import delegar as _delegar_real, ResultadoDelegado


def primera_frase(texto, max_chars=160):
    """Primera frase de un texto, acotada — para anuncios hablables de 1 frase."""
    t = " ".join((texto or "").split())
    for sep in (". ", "! ", "? "):
        i = t.find(sep)
        if i > 0:
            t = t[:i + 1]
            break
    return t if len(t) <= max_chars else t[:max_chars].rstrip() + "..."


def _describir(comando, max_chars=70):
    t = " ".join((comando or "").split())
    return t if len(t) <= max_chars else t[:max_chars].rstrip() + "..."


class DelegadorFondo:
    """Una delegación en fondo a la vez; resultado por cola de eventos + historial."""

    def __init__(self, delegar_fn=None, publicar_fn=None, registrar_fn=None):
        self._delegar = delegar_fn if delegar_fn is not None else _delegar_real
        self._publicar = publicar_fn if publicar_fn is not None else publicar
        self._registrar = registrar_fn if registrar_fn is not None else registrar
        self._hilo = None
        self._lock = threading.Lock()
        self.descripcion = None    # qué tarea corre (para el TTS de "ocupado")

    def ocupado(self):
        return self._hilo is not None and self._hilo.is_alive()

    def lanzar(self, final, comando, base, permitidos, historial=None, extra=None):
        """Arranca la delegación en un hilo. False (sin encolar) si hay una en curso."""
        with self._lock:
            if self.ocupado():
                return False
            self.descripcion = _describir(comando)
            self._hilo = threading.Thread(
                target=self._correr, name="delegado-fondo", daemon=True,
                args=(final, comando, base, permitidos, historial, extra or {}))
            self._hilo.start()
            return True

    def esperar(self):
        """Bloquea hasta que la tarea en fondo termine (acotado por el timeout
        interno de `delegar`). No hace nada si no hay tarea."""
        hilo = self._hilo
        if hilo is not None and hilo.is_alive():
            hilo.join()

    # --- hilo de trabajo -----------------------------------------------------

    def _correr(self, final, comando, base, permitidos, historial, extra):
        tarea = _describir(comando)

        def al_denegar(herramienta, motivo):
            # La denegación YA ocurrió (política intacta); esto solo la anuncia.
            self._publicar(
                "acceso_denegado_delegado",
                f"Oye, en la tarea '{tarea}', Claude Code intentó usar {herramienta} "
                f"fuera de lo permitido y se lo denegué. La tarea siguió con el resto.",
                datos={"orden": comando, "herramienta": herramienta, "motivo": motivo})

        try:
            rd = self._delegar(comando, cwd=base, permitidos=permitidos,
                               al_denegar=al_denegar)
        except Exception as e:   # delegar() no lanza por contrato; red por si el fake/SDK sí
            rd = ResultadoDelegado(False, "delegada-error", f"{type(e).__name__}: {e}", {})

        try:
            self._registrar(comando, final, rd.estado,
                            resultado=rd.resumen if rd.ok else None,
                            error=None if rd.ok else rd.resumen,
                            ruta=historial,
                            extra={**extra, "en_fondo": True, "delegado": rd.detalles})
        finally:
            if rd.ok:
                self._publicar(
                    "tarea_terminada",
                    f"Ya terminé la tarea que me encargaste: {tarea}. {primera_frase(rd.resumen)}",
                    datos={"orden": comando, "resumen": rd.resumen, "detalles": rd.detalles})
            else:
                self._publicar(
                    "tarea_fallida",
                    f"Te aviso: la tarea '{tarea}' falló. {primera_frase(rd.resumen)}",
                    datos={"orden": comando, "motivo": rd.resumen, "detalles": rd.detalles})
            self.descripcion = None
