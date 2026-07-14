r"""Pruebas de la cola de eventos + delegación asíncrona (Fase 3 · Sesión 3),
sin micrófono/TTS/SDK reales (todo inyectado).

  1. eventos.publicar/drenar: FIFO, drenado vacía, thread-safe (varios hilos).
  2. Anuncio NO sale fuera de IDLE: publicar durante una orden no habla nada;
     el evento espera hasta anunciar_pendientes (que habla y registra canal='proactivo').
  3. DelegadorFondo: lanzar -> respuesta inmediata; al terminar publica
     tarea_terminada/tarea_fallida y registra en historial con en_fondo=true.
  4. Concurrencia acotada: segunda delegación con una en curso -> rechazada
     hablando ('delegada-rechazada-ocupado'), sin encolar trabajo.
  5. Denegación del delegado -> publica acceso_denegado_delegado (política intacta).
  6. Gate por voz + fondo: cancelado NO lanza; confirmado delega en fondo.
"""
import sys
import json
import queue
import tempfile
import threading
from pathlib import Path

VOZ = Path(__file__).parent
sys.path.insert(0, str(VOZ))
sys.path.insert(0, str(VOZ.parent / "router"))

from schema import Clasificacion, Params
from delegado import ResultadoDelegado
import eventos
from fondo import DelegadorFondo, primera_frase
from orquestador import atender_voz, anunciar_pendientes

fallos = []


def check(cond, etiqueta):
    print(f"  {'OK ' if cond else 'MAL'} | {etiqueta}")
    if not cond:
        fallos.append(etiqueta)


def clas(intent="claude_code", action="programar", target=None, risk="bajo", clarif=None):
    return Clasificacion(intent=intent, action=action, params=Params(target=target),
                         risk=risk, confidence=0.9, clarification_needed=clarif)


class FakeVoz:
    def __init__(self, respuestas=None):
        self.dichos = []
        self.respuestas = list(respuestas or [])

    def hablar(self, texto):
        self.dichos.append(texto)

    def preguntar(self, texto):
        self.dichos.append(texto)
        return self.respuestas.pop(0) if self.respuestas else None


def make_clasificar(c):
    return lambda texto: (c, 1.0)


def sin_delegar(*a, **k):
    raise AssertionError("con fondo activo NO debe delegarse síncrono")


def leer_hist(ruta):
    if not Path(ruta).exists():
        return []
    return [json.loads(l) for l in Path(ruta).read_text(encoding="utf-8").splitlines()]


# --- 1. Cola: publicar / drenar ---------------------------------------------
print("== 1. COLA DE EVENTOS ==")
c = queue.Queue()
eventos.publicar("tarea_terminada", "listo uno", datos={"n": 1}, cola=c)
eventos.publicar("tarea_fallida", "falló dos", cola=c)
evs = eventos.drenar(cola=c)
check([e["tipo"] for e in evs] == ["tarea_terminada", "tarea_fallida"],
      "publicar/drenar en orden FIFO")
check(evs[0]["mensaje_hablable"] == "listo uno" and evs[0]["datos"] == {"n": 1}
      and evs[0]["timestamp"], "evento con tipo/mensaje/timestamp/datos")
check(eventos.drenar(cola=c) == [], "drenado deja la cola vacía")

c2 = queue.Queue()
hilos = [threading.Thread(target=lambda i=i: [
    eventos.publicar("tarea_terminada", f"h{i}-{j}", cola=c2) for j in range(5)])
    for i in range(8)]
[h.start() for h in hilos]
[h.join() for h in hilos]
check(len(eventos.drenar(cola=c2)) == 40, "publicar desde 8 hilos -> 40 eventos (thread-safe)")

check(primera_frase("Hice A. Luego hice B y C.") == "Hice A.",
      "primera_frase corta en la primera oración")
check(len(primera_frase("x" * 500)) <= 163, "primera_frase acota longitud")


# --- 2. El anuncio espera: NO se habla fuera de IDLE -------------------------
print("\n== 2. ANUNCIO SOLO EN IDLE (el evento espera) ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue()
    # llega un evento de fondo ANTES/DURANTE una orden en curso...
    eventos.publicar("tarea_terminada", "Ya terminé la tarea de fondo.", cola=cola)
    voz = FakeVoz()
    lista = clas(intent="file_op", action="crear", target="x.txt", risk="bajo")
    atender_voz("crea x.txt", "crea x.txt", make_clasificar(lista), voz,
                base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist)
    check(all("terminé la tarea de fondo" not in d for d in voz.dichos),
          "durante la orden NO se habla el anuncio (espera en cola)")
    # ...y solo al volver a IDLE se anuncia
    n = anunciar_pendientes(voz, historial=hist, cola=cola)
    check(n == 1 and voz.dichos[-1] == "Ya terminé la tarea de fondo.",
          "en IDLE anunciar_pendientes habla el anuncio")
    ult = leer_hist(hist)[-1]
    check(ult["estado"] == "anuncio" and ult["canal"] == "proactivo",
          "anuncio registrado en historial con canal='proactivo'")
    check(anunciar_pendientes(voz, historial=hist, cola=cola) == 0,
          "sin eventos pendientes -> no habla nada")


# --- 3. Delegación asíncrona: terminada / fallida ----------------------------
print("\n== 3. DELEGACIÓN ASÍNCRONA ==")

def montar(rd, libera, cola, llamadas=None, con_denegacion=None):
    """DelegadorFondo con delegar falso que espera `libera` antes de terminar."""
    def fake_delegar(orden, cwd=None, permitidos=None, al_denegar=None):
        (llamadas if llamadas is not None else []).append(orden)
        if con_denegacion:
            al_denegar(*con_denegacion)      # simula el aviso del callback de permisos
        libera.wait(timeout=5)
        return rd
    pub = lambda tipo, msg, datos=None: eventos.publicar(tipo, msg, datos, cola=cola)
    return DelegadorFondo(delegar_fn=fake_delegar, publicar_fn=pub)

with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue(); libera = threading.Event(); llamadas = []
    rd_ok = ResultadoDelegado(True, "delegada-ejecutada",
                              "Creé el script pedido. Además probé que corre.", {"num_turns": 2})
    fondo = montar(rd_ok, libera, cola, llamadas)
    voz = FakeVoz()

    e = atender_voz("hazme un script que liste archivos", "hazme un script que liste archivos",
                    make_clasificar(clas()), voz, base=base, permitidos=[base],
                    delegar_fn=sin_delegar, historial=hist, fondo=fondo)
    check(e["estado"] == "delegada-en-fondo" and "encargué" in voz.dichos[-1],
          "claude_code post-gate -> respuesta inmediata + estado delegada-en-fondo")
    check(fondo.ocupado() and eventos.drenar(cola=cola) == [],
          "mientras trabaja: ocupado, sin eventos aún")

    libera.set(); fondo.esperar()
    check(not fondo.ocupado() and llamadas == ["hazme un script que liste archivos"],
          "el hilo delegó la orden real y terminó")
    evs = eventos.drenar(cola=cola)
    check(len(evs) == 1 and evs[0]["tipo"] == "tarea_terminada"
          and "Creé el script pedido." in evs[0]["mensaje_hablable"],
          "al terminar publica tarea_terminada con resumen de 1 frase")
    h = leer_hist(hist)
    reg = [x for x in h if x["estado"] == "delegada-ejecutada"]
    check(len(reg) == 1 and reg[0].get("en_fondo") is True
          and reg[0].get("canal") == "voz",
          "resultado real registrado en historial (en_fondo, canal voz)")

with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue(); libera = threading.Event(); libera.set()
    rd_mal = ResultadoDelegado(False, "delegada-error", "Timeout: el delegado excedió 180s.", {})
    fondo = montar(rd_mal, libera, cola)
    voz = FakeVoz()
    atender_voz("haz una tarea larga", "haz una tarea larga", make_clasificar(clas()), voz,
                base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist, fondo=fondo)
    fondo.esperar()
    evs = eventos.drenar(cola=cola)
    check(len(evs) == 1 and evs[0]["tipo"] == "tarea_fallida"
          and "falló" in evs[0]["mensaje_hablable"],
          "delegación que falla -> publica tarea_fallida con motivo corto")
    check(any(x["estado"] == "delegada-error" for x in leer_hist(hist)),
          "el error real queda en historial")

# El hilo jamás muere mudo: delegar_fn que LANZA -> tarea_fallida igual
with tempfile.TemporaryDirectory() as td:
    hist = Path(td) / "h.jsonl"; cola = queue.Queue()
    def revienta(orden, cwd=None, permitidos=None, al_denegar=None):
        raise RuntimeError("crash inesperado")
    fondo = DelegadorFondo(delegar_fn=revienta,
                           publicar_fn=lambda t, m, datos=None: eventos.publicar(t, m, datos, cola=cola))
    fondo.lanzar(clas(), "orden x", Path(td), [Path(td)], historial=hist)
    fondo.esperar()
    evs = eventos.drenar(cola=cola)
    check(len(evs) == 1 and evs[0]["tipo"] == "tarea_fallida" and
          "RuntimeError" in evs[0]["datos"]["motivo"],
          "excepción del delegar -> tarea_fallida (el hilo no muere mudo)")


# --- 4. Concurrencia acotada: UNA delegación a la vez ------------------------
print("\n== 4. UNA DELEGACIÓN EN FONDO A LA VEZ ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue(); libera = threading.Event(); llamadas = []
    fondo = montar(ResultadoDelegado(True, "delegada-ejecutada", "ok", {}), libera, cola, llamadas)
    voz = FakeVoz()
    atender_voz("primera tarea de código", "primera tarea de código", make_clasificar(clas()),
                voz, base=base, permitidos=[base], delegar_fn=sin_delegar,
                historial=hist, fondo=fondo)

    voz2 = FakeVoz()
    e2 = atender_voz("segunda tarea de código", "segunda tarea de código", make_clasificar(clas()),
                     voz2, base=base, permitidos=[base], delegar_fn=sin_delegar,
                     historial=hist, fondo=fondo)
    check(e2["estado"] == "delegada-rechazada-ocupado" and "anterior" in voz2.dichos[-1],
          "segunda delegación con una en curso -> lo dice y NO encola")
    # una orden LOCAL sí puede correr mientras el delegado trabaja
    voz3 = FakeVoz()
    lista = clas(intent="file_op", action="crear", target="y.txt", risk="bajo")
    e3 = atender_voz("crea y.txt", "crea y.txt", make_clasificar(lista), voz3,
                     base=base, permitidos=[base], delegar_fn=sin_delegar,
                     historial=hist, fondo=fondo)
    check(e3["estado"] == "ejecutada" and (base / "y.txt").exists(),
          "orden local se ejecuta MIENTRAS el delegado sigue en fondo")

    libera.set(); fondo.esperar()
    check(llamadas == ["primera tarea de código"],
          "solo la primera tarea llegó al delegado (la segunda no se encoló)")
    evs = eventos.drenar(cola=cola)
    check(len(evs) == 1 and evs[0]["tipo"] == "tarea_terminada",
          "un solo anuncio de término (el de la primera)")


# --- 5. Denegación del delegado -> evento ------------------------------------
print("\n== 5. DENEGACIÓN DEL DELEGADO PUBLICA EVENTO ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    cola = queue.Queue(); libera = threading.Event(); libera.set()
    rd = ResultadoDelegado(True, "delegada-ejecutada", "Hice lo que pude dentro del sandbox.",
                           {"denegaciones": 1})
    fondo = montar(rd, libera, cola,
                   con_denegacion=("WebFetch", "herramienta 'WebFetch' fuera de la politica del sandbox"))
    voz = FakeVoz()
    atender_voz("busca algo y arma un reporte", "busca algo y arma un reporte",
                make_clasificar(clas()), voz, base=base, permitidos=[base],
                delegar_fn=sin_delegar, historial=hist, fondo=fondo)
    fondo.esperar()
    evs = eventos.drenar(cola=cola)
    tipos = [e["tipo"] for e in evs]
    check(tipos == ["acceso_denegado_delegado", "tarea_terminada"],
          "denegación publica evento ANTES del desenlace (FIFO)")
    den = evs[0]
    check("WebFetch" in den["mensaje_hablable"] and "denegué" in den["mensaje_hablable"]
          and den["datos"]["herramienta"] == "WebFetch",
          "el anuncio dice QUÉ intentó y que se denegó (política intacta)")


# --- 6. Gate por voz + fondo --------------------------------------------------
print("\n== 6. GATE + DELEGACIÓN EN FONDO ==")
DESTRUCTIVA = clas(intent="claude_code", action="borrar", target="el módulo viejo",
                   risk="destructivo")
for resp, estado_esp, lanza in [("confirmo", "delegada-en-fondo", True),
                                ("no", "gateada-cancelada", False),
                                (None, "gateada-cancelada", False)]:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve(); hist = base / "h.jsonl"
        cola = queue.Queue(); libera = threading.Event(); libera.set(); llamadas = []
        fondo = montar(ResultadoDelegado(True, "delegada-ejecutada", "ok", {}),
                       libera, cola, llamadas)
        voz = FakeVoz([resp])
        e = atender_voz("borra y reescribe el módulo", "borra y reescribe el módulo",
                        make_clasificar(DESTRUCTIVA), voz, base=base, permitidos=[base],
                        delegar_fn=sin_delegar, historial=hist, fondo=fondo)
        fondo.esperar()
        check(e["estado"] == estado_esp and (len(llamadas) == 1) == lanza,
              f"gate claude_code resp={resp!r} -> {estado_esp}, lanza_fondo={lanza}")


# --- 7. TTS: resiliente al Ctrl+C Y sin fallos silenciosos -------------------
# Bug S3-a: Ctrl+C a media frase dejaba el motor pyttsx3 'pegado'.
# Bug S3-b (adenda): SAPI reproducía por SU PROPIA salida (bocinas muteadas) y no
# por el default -> ahora hablar() sintetiza a WAV, VERIFICA duración > 0 y
# reproduce por sounddevice; si la síntesis sale vacía levanta SintesisVacia.
print("\n== 7. TTS (anti-silencio + resiliente al Ctrl+C) ==")
from tts import VozTTS, SintesisVacia
import numpy as np
import soundfile as sf


class MotorFalso:
    """Simula pyttsx3: sintetiza a archivo; puede llegar 'pegado', interrumpirse
    o fallar en silencio (no escribir / escribir un WAV vacío)."""
    def __init__(self, fallas=0, interrumpe=False, escribe=True, vacio=False):
        self.fallas = fallas; self.interrumpe = interrumpe
        self.escribe = escribe; self.vacio = vacio
        self.saves = []; self.end_loops = 0; self._pendiente = None

    def getProperty(self, k): return []
    def setProperty(self, k, v): pass

    def save_to_file(self, texto, ruta):
        self.saves.append(texto); self._pendiente = ruta

    def runAndWait(self):
        if self.interrumpe:
            self.interrumpe = False
            raise KeyboardInterrupt()
        if self.fallas:
            self.fallas -= 1
            raise RuntimeError("run loop already started")
        if self._pendiente and self.escribe:
            n = 0 if self.vacio else 800
            sf.write(self._pendiente, np.full(n, 0.1, dtype=np.float32), 16000)
        self._pendiente = None

    def endLoop(self): self.end_loops += 1


def tts_con(motor, device=None):
    reproducciones = []
    t = VozTTS(device=device, motor_fn=lambda: motor,
               reproducir_fn=lambda a, sr, d: reproducciones.append((len(a), sr, d)))
    return t, reproducciones


t, rep = tts_con(MotorFalso(), device=7)
t.hablar("hola")
check(rep == [(800, 16000, 7)],
      "hablar(): sintetiza, VERIFICA audio > 0 y reproduce por el device configurado")

t, rep = tts_con(MotorFalso(fallas=1))       # motor pegado por interrupción previa
t.hablar("hola")
check(t._motor_fn().end_loops == 1 and len(rep) == 1 and rep[0][0] > 0,
      "motor pegado ('run loop already started') -> endLoop + reintento, sí suena")

m2 = MotorFalso(interrumpe=True)             # Ctrl+C a media síntesis
t, rep = tts_con(m2)
try:
    t.hablar("adios")
    check(False, "Ctrl+C a media frase debe propagarse")
except KeyboardInterrupt:
    check(m2.end_loops == 1 and rep == [],
          "Ctrl+C a media frase -> endLoop ANTES de propagar; no reproduce a medias")

for kw, caso in [({"escribe": False}, "no escribe el WAV"),
                 ({"vacio": True}, "escribe un WAV de 0 muestras")]:
    t, rep = tts_con(MotorFalso(**kw))
    try:
        t.hablar("frase")
        check(False, f"síntesis que {caso} debía levantar SintesisVacia")
    except SintesisVacia:
        check(rep == [], f"síntesis que {caso} -> SintesisVacia (ya NO falla en silencio)")

# Mensajes de fallo del fondo: interrupción por cierre y motivo vacío
with tempfile.TemporaryDirectory() as td:
    hist = Path(td) / "h.jsonl"; cola = queue.Queue()
    pub = lambda t, msg, datos=None: eventos.publicar(t, msg, datos, cola=cola)
    for resumen, esperado in [
        ("Command failed with exit code 3221225786 (exit code: 3221225786)",
         "Se interrumpió por el cierre"),
        ("(sin resumen)", "No alcanzó a decirme el motivo"),
    ]:
        f = DelegadorFondo(
            delegar_fn=lambda o, cwd=None, permitidos=None, al_denegar=None, r=resumen:
                ResultadoDelegado(False, "delegada-error", r, {}),
            publicar_fn=pub)
        f.lanzar(clas(), "tarea x", Path(td), [Path(td)], historial=hist)
        f.esperar()
        ev = eventos.drenar(cola=cola)[0]
        check(esperado in ev["mensaje_hablable"],
              f"fallo con resumen {resumen[:24]!r} -> anuncio dice {esperado!r}")


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print("   -", f)
else:
    print("PASS: cola de eventos + delegación asíncrona + anuncios correctos.")
sys.exit(0 if not fallos else 1)
