r"""Pruebas del puente UI↔voz (Fase 4 · Sesión 1), sin ventana/mic/STT/TTS/SDK
reales — todo inyectado, igual que el resto de la suite de voz.

  1. Los 7 estados del orquestador llegan al hook de notificación.
  2. Orden escrita (PuenteUI.enviar_orden) recorre el pipeline completo.
  3. Gate resuelto por clic (UI gana la carrera contra un mic lento).
  4. Gate resuelto por voz con clic tardío descartado (y viceversa).
  5. Clarificación resuelta por texto de la UI.
  6. Un suscriptor de la UI que LANZA (crash/cierre) no rompe el flujo de voz.
  7. Arranque sin ventana: el camino de consola nunca importa pywebview.
"""
import builtins
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path

VOZ = Path(__file__).parent.parent / "voz"
UI = Path(__file__).parent
sys.path.insert(0, str(UI))
sys.path.insert(0, str(VOZ))
sys.path.insert(0, str(VOZ.parent / "router"))

from schema import Clasificacion, Params
from delegado import ResultadoDelegado
import notificador
from notificador import suscribir, desuscribir, responder_entrada, PROCESANDO
import orquestador as orq
from orquestador import atender_voz
from fondo import DelegadorFondo
from puente import PuenteUI
import eventos

fallos = []


def check(cond, etiqueta):
    print(f"  {'OK ' if cond else 'MAL'} | {etiqueta}")
    if not cond:
        fallos.append(etiqueta)


def clas(intent="file_op", action="crear", target=None, risk="bajo", clarif=None):
    return Clasificacion(intent=intent, action=action, params=Params(target=target),
                         risk=risk, confidence=0.9, clarification_needed=clarif)


def make_clasificar(reglas, defecto):
    def f(texto):
        for sub, c in reglas:
            if sub in texto:
                return c, 1.0
        return defecto, 1.0
    return f


def sin_delegar(*a, **k):
    raise AssertionError("no debería delegar en estos tests")


class FakeVoz:
    """Igual que en test_eventos.py: registra lo dicho, respuestas guionadas."""
    def __init__(self, respuestas=None):
        self.dichos = []
        self.preguntas = []
        self.respuestas = list(respuestas or [])

    def hablar(self, texto):
        self.dichos.append(texto)

    def preguntar(self, texto):
        self.preguntas.append(texto)
        return self.respuestas.pop(0) if self.respuestas else None


class ColectorEventos:
    """Suscriptor de prueba: guarda cada evento notificado."""
    def __init__(self):
        self.eventos = []

    def __call__(self, evento):
        self.eventos.append(evento)

    def tipos(self):
        return [e["tipo"] for e in self.eventos]


def limpiar_suscriptores():
    with notificador._lock_subs:
        notificador._suscriptores.clear()
    with notificador._lock_espera:
        notificador._receptor_activo["cb"] = None
    if PROCESANDO.locked():
        PROCESANDO.release()


# --- 1. Los 7 estados llegan al hook ----------------------------------------
print("== 1. LOS 7 ESTADOS DEL ORQUESTADOR LLEGAN AL HOOK ==")
limpiar_suscriptores()
col = ColectorEventos()
suscribir(col)

with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue(); libera = threading.Event(); libera.set()

    def fake_delegar(orden, cwd=None, permitidos=None, al_denegar=None):
        return ResultadoDelegado(True, "delegada-ejecutada", "hecho", {})

    fondo = DelegadorFondo(
        delegar_fn=fake_delegar,
        publicar_fn=lambda t, m, datos=None: eventos.publicar(t, m, datos, cola=cola))

    # Escenario A: GATEADA (claude_code) confirmada -> gateado + tarea_en_fondo.
    voz = FakeVoz(["confirmo"])
    destructiva = clas(intent="claude_code", action="borrar", target="algo", risk="destructivo")
    atender_voz("borra y reescribe", "borra y reescribe", make_clasificar([], destructiva),
               voz, base=base, permitidos=[base], delegar_fn=sin_delegar,
               historial=hist, fondo=fondo)
    fondo.esperar()

    # Escenario B: CLARIFICACION -> clarificacion.
    voz2 = FakeVoz(["notas.txt"])
    (base / "notas.txt").write_text("n", encoding="utf-8")
    reglas = [("Aclaración", clas(intent="file_op", action="mover", target="notas.txt", risk="bajo"))]
    defecto = clas(intent="file_op", action="mover", risk="medio", clarif="¿Qué archivo?")
    atender_voz("mueve el archivo", "mueve el archivo", make_clasificar(reglas, defecto),
               voz2, base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist)

    # Escenario C: anuncio (drenado manual, como hace anunciar_pendientes).
    voz3 = FakeVoz()
    orq.anunciar_pendientes(voz3, historial=hist, cola=cola)

desuscribir(col)
esperados = {"procesando", "gateado", "tarea_en_fondo", "clarificacion", "anuncio"}
check(esperados.issubset(set(col.tipos())),
      f"orquestador notifica procesando/gateado/tarea_en_fondo/clarificacion/anuncio "
      f"(vistos: {sorted(set(col.tipos()))})")

# 'idle' y 'capturando' los emite ejecutar_bucle/captura, no atender_voz directo:
# se validan en el bloque 2 (arranque sin ventana), que corre el bucle completo.


# --- 2. Orden escrita recorre el pipeline completo (+ idle/capturando) ------
print("\n== 2. ORDEN ESCRITA (ejecutar_bucle + PuenteUI.enviar_orden) ==")
limpiar_suscriptores()
col2 = ColectorEventos()
suscribir(col2)

import asistente as asis


class FakeCapturaBucle:
    """Simula CapturaPTT: primera llamada devuelve audio real (dispara
    on_inicio); a partir de la 2a corta el bucle con KeyboardInterrupt (como
    haría un Ctrl+C real), permitiendo inspeccionar lo notificado."""
    def __init__(self, audio):
        self.audio = audio
        self.llamadas = 0

    def capturar_una_orden(self, timeout=None, on_inicio=None):
        self.llamadas += 1
        if self.llamadas == 1:
            if on_inicio:
                on_inicio()
            return self.audio
        raise KeyboardInterrupt()

    def cerrar(self):
        pass


class FakeSTT:
    def __init__(self, texto):
        self.texto = texto

    def transcribir(self, audio):
        return self.texto


with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    import numpy as np
    audio_falso = np.zeros(1600, dtype=np.float32)
    captura_fake = FakeCapturaBucle(audio_falso)
    stt_fake = FakeSTT("crea hola.txt")
    voz_bucle = FakeVoz([])
    fondo_bucle = DelegadorFondo(delegar_fn=sin_delegar)
    lista = clas(intent="file_op", action="crear", target="hola.txt", risk="bajo")
    clasificar_fn = make_clasificar([], lista)

    # ejecutar_bucle usa SANDBOX/DIRECTORIOS_PERMITIDOS por defecto en atender_voz
    # (no acepta base/historial) -> parcheamos temporalmente para dirigir a `base`.
    orig_atender_voz = asis.atender_voz

    def atender_voz_dirigido(comando, cruda, cfn, v, fondo=None):
        return orig_atender_voz(comando, cruda, cfn, v, base=base, permitidos=[base],
                                delegar_fn=sin_delegar, historial=hist, fondo=fondo)

    asis.atender_voz = atender_voz_dirigido
    try:
        latencias = asis.ejecutar_bucle(voz_bucle, stt_fake, captura_fake, fondo_bucle,
                                        clasificar_fn, {"hotkey": "f8"})
    finally:
        asis.atender_voz = orig_atender_voz

    desuscribir(col2)
    check((base / "hola.txt").exists(), "ejecutar_bucle: la orden (LISTA) se ejecutó de verdad")
    check({"idle", "capturando", "procesando"}.issubset(set(col2.tipos())),
          f"ejecutar_bucle notifica idle/capturando/procesando (vistos: {sorted(set(col2.tipos()))})")
    check(len(latencias) == 1, "ejecutar_bucle devuelve 1 latencia medida")

# Orden escrita vía PuenteUI, sobre el MISMO atender_voz (pipeline real).
limpiar_suscriptores()
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    voz_ui = FakeVoz([])
    fondo_ui = DelegadorFondo(delegar_fn=sin_delegar)
    lista = clas(intent="file_op", action="crear", target="desde_ui.txt", risk="bajo")

    def cfn_dirigido(texto):
        return lista, 1.0

    import orquestador as orq_mod

    orig = orq_mod.atender_voz     # el REAL, antes de parchear (evitar recursión)

    def atender_voz_ui(comando, cruda, cfn, v, fondo=None):
        return orig(comando, cruda, cfn, v, base=base, permitidos=[base],
                   delegar_fn=sin_delegar, historial=hist, fondo=fondo)

    puente = PuenteUI(voz_ui, cfn_dirigido, fondo_ui)
    # `enviar_orden` importa `atender_voz` de `orquestador` dentro del hilo; para
    # dirigirlo a nuestra base de prueba, parcheamos el módulo orquestador.
    orq_mod.atender_voz = atender_voz_ui
    try:
        r = puente.enviar_orden("crea desde_ui.txt")
        check(r.get("ok"), "enviar_orden acepta y arranca el pipeline")
        t0 = time.time()
        while (base / "desde_ui.txt").exists() is False and time.time() - t0 < 3:
            time.sleep(0.02)
    finally:
        orq_mod.atender_voz = orig
    check((base / "desde_ui.txt").exists(),
          "orden ESCRITA desde la UI recorre el pipeline completo y ejecuta de verdad")


# --- 3/4. Gate: clic gana, voz gana, tardío se descarta ---------------------
print("\n== 3/4. GATE POR CLIC / VOZ (primera respuesta gana) ==")
sys.path.insert(0, str(VOZ))
from asistente import Voz as VozReal


class CapturaLenta:
    """Simula PTT: tarda `demora` s en 'contestar' con audio (o nunca, si None).

    El caso "nunca" simula el timeout real de 15 s del mic con un valor
    reducido (0.5 s) pero DELIBERADAMENTE mucho más largo que el margen que
    los tests dan a la UI para responder primero (0.05 s) — igual que en
    producción la UI (segundos) siempre gana cómodamente contra el timeout
    real (15 s). Sin ese margen, un valor cercano crea una carrera 50/50
    dependiente del scheduler, no del comportamiento real.
    """
    def __init__(self, demora=None, audio=None):
        self.demora = demora
        self.audio = audio

    def capturar_una_orden(self, timeout=None):
        if self.demora is None:
            time.sleep(0.5)
            return None                       # nunca hay presión -> timeout
        time.sleep(self.demora)
        return self.audio


class TTSFake:
    def hablar(self, texto):
        pass


class STTFake:
    def __init__(self, texto):
        self.texto = texto

    def transcribir(self, audio):
        return self.texto


limpiar_suscriptores()
# Caso A: la UI responde antes de que el mic tenga oportunidad -> UI gana.
voz_real = VozReal(TTSFake(), CapturaLenta(demora=None), STTFake("no debería usarse"))
resultado = {}

def preguntar_en_hilo():
    resultado["texto"] = voz_real.preguntar("¿Confirmas?")

hilo = threading.Thread(target=preguntar_en_hilo, daemon=True)
hilo.start()
time.sleep(0.05)   # dar tiempo a que preguntar() registre el receptor de la UI
ok = responder_entrada("confirmo")
hilo.join(timeout=5)
check(ok and resultado.get("texto") == "confirmo",
      "gate resuelto por CLIC: responder_entrada gana y devuelve True (alguien esperaba)")

# Caso B: nadie está esperando (ya se resolvió) -> False, no falla.
ok2 = responder_entrada("tarde")
check(ok2 is False, "responder_entrada tras resolverse -> False (nadie escuchaba), no lanza")

# Caso C: la voz responde rápido; un clic tardío de la UI se descarta.
voz_real2 = VozReal(TTSFake(), CapturaLenta(demora=0.05, audio="AUDIO"), STTFake("confirmo"))
resultado2 = {}

def preguntar_en_hilo2():
    resultado2["texto"] = voz_real2.preguntar("¿Confirmas?")

hilo2 = threading.Thread(target=preguntar_en_hilo2, daemon=True)
hilo2.start()
hilo2.join(timeout=5)
tarde = responder_entrada("cancelar")   # llega DESPUÉS de que la voz ya resolvió
check(resultado2.get("texto") == "confirmo" and tarde is False,
      "gate resuelto por VOZ primero: clic tardío de la UI se descarta (no cambia el resultado)")


# --- 5. Clarificación por texto de la UI ------------------------------------
print("\n== 5. CLARIFICACIÓN RESUELTA POR TEXTO DE LA UI ==")
voz_clarif = VozReal(TTSFake(), CapturaLenta(demora=None), STTFake("no debería usarse"))
resultado3 = {}

def preguntar_clarif():
    resultado3["texto"] = voz_clarif.preguntar("¿Qué archivo muevo?")

hilo3 = threading.Thread(target=preguntar_clarif, daemon=True)
hilo3.start()
time.sleep(0.05)
puente_clarif = PuenteUI(None, None, None)
ok3 = puente_clarif.responder_clarificacion("notas.txt")
hilo3.join(timeout=5)
check(ok3 and resultado3.get("texto") == "notas.txt",
      "PuenteUI.responder_clarificacion resuelve el MISMO preguntar() que la voz")


# --- 6. Un suscriptor roto NO tumba el flujo (voz sigue viva) ---------------
print("\n== 6. SUSCRIPTOR ROTO (crash/cierre de ventana) NO ROMPE LA VOZ ==")
limpiar_suscriptores()

def suscriptor_roto(evento):
    raise RuntimeError("la ventana ya se cerró / crasheó")

suscribir(suscriptor_roto)
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    voz4 = FakeVoz([])
    lista = clas(intent="file_op", action="crear", target="pese_al_crash.txt", risk="bajo")
    e = atender_voz("crea pese_al_crash.txt", "crea pese_al_crash.txt", make_clasificar([], lista),
                    voz4, base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist)
    check(e["estado"] == "ejecutada" and (base / "pese_al_crash.txt").exists(),
          "con un suscriptor que LANZA, atender_voz completa igual (la voz sigue intacta)")
limpiar_suscriptores()


# --- 7. Arranque sin ventana: el camino de consola NUNCA importa pywebview --
print("\n== 7. ARRANQUE SIN VENTANA (no toca pywebview) ==")
cfg_real = asis.cargar_config()
check(cfg_real.get("ui") is False, "config_voz.json real del repo trae 'ui': false por defecto")

_import_original = builtins.__import__


def _import_vigilado(nombre, *a, **k):
    if nombre == "webview" or nombre.startswith("webview."):
        raise AssertionError("el camino sin ventana NO debe importar pywebview")
    return _import_original(nombre, *a, **k)

builtins.__import__ = _import_vigilado
try:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve(); hist = base / "h.jsonl"
        import numpy as np
        captura_fake2 = FakeCapturaBucle(np.zeros(1600, dtype=np.float32))
        stt_fake2 = FakeSTT("crea sin_ventana.txt")
        voz_sv = FakeVoz([])
        fondo_sv = DelegadorFondo(delegar_fn=sin_delegar)
        lista2 = clas(intent="file_op", action="crear", target="sin_ventana.txt", risk="bajo")

        orig2 = asis.atender_voz

        def atender_dirigido2(comando, cruda, cfn, v, fondo=None):
            return orig2(comando, cruda, cfn, v, base=base, permitidos=[base],
                        delegar_fn=sin_delegar, historial=hist, fondo=fondo)

        asis.atender_voz = atender_dirigido2
        try:
            asis.ejecutar_bucle(voz_sv, stt_fake2, captura_fake2, fondo_sv,
                                lambda t: (lista2, 1.0), {"hotkey": "f8"})
        finally:
            asis.atender_voz = orig2
    check(True, "ejecutar_bucle (camino sin ventana) corrió completo sin tocar pywebview")
except AssertionError as e:
    check(False, f"se intentó importar pywebview en el camino sin ventana: {e}")
finally:
    builtins.__import__ = _import_original


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print("   -", f)
else:
    print("PASS: puente UI (estados, orden escrita, gate por clic/voz, "
          "clarificación, resiliencia, arranque sin ventana) correcto.")
sys.exit(0 if not fallos else 1)
