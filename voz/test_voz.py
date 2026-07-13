r"""Pruebas del pipeline de voz (Fase 3 · Sesión 2), sin micrófono/STT/TTS reales.

  1. RingBufferPreroll: el audio ANTERIOR a la señal (pre-roll) entra en la captura.
  2. es_valida / confirmar_voz: políticas de texto.
  3. Gate por voz: 'confirmo'/'sí' ejecuta; 'seguro'/silencio(None)/vacío CANCELAN.
  4. Clarificación por voz: un ciclo -> re-clasifica y ejecuta; doble -> aborta.
  5. LISTA por voz -> ejecuta y registra con canal='voz' + transcripcion_cruda.
"""
import sys
import json
import tempfile
from pathlib import Path

import numpy as np

VOZ = Path(__file__).parent
sys.path.insert(0, str(VOZ))
sys.path.insert(0, str(VOZ.parent / "router"))

from schema import Clasificacion, Params
from captura import RingBufferPreroll
import orquestador as orq
from orquestador import es_valida, confirmar_voz, atender_voz

fallos = []


def check(cond, etiqueta):
    print(f"  {'OK ' if cond else 'MAL'} | {etiqueta}")
    if not cond:
        fallos.append(etiqueta)


def clas(intent="file_op", action="crear", target=None, destination=None,
         content=None, risk="bajo", clarif=None):
    return Clasificacion(intent=intent, action=action,
                         params=Params(target=target, destination=destination, content=content),
                         risk=risk, confidence=0.9, clarification_needed=clarif)


class FakeVoz:
    """Registra lo dicho y devuelve respuestas guionadas para preguntar()."""
    def __init__(self, respuestas=None):
        self.dichos = []
        self.preguntas = []
        self.respuestas = list(respuestas or [])

    def hablar(self, texto):
        self.dichos.append(texto)

    def preguntar(self, texto):
        self.preguntas.append(texto)
        return self.respuestas.pop(0) if self.respuestas else None


def make_clasificar(reglas, defecto):
    def f(texto):
        for sub, c in reglas:
            if sub in texto:
                return c, 1.0
        return defecto, 1.0
    return f


def sin_delegar(*a, **k):
    raise AssertionError("no debería delegar en estos tests")


# --- 1. RingBufferPreroll --------------------------------------------------
print("== 1. RING BUFFER / PRE-ROLL ==")
rb = RingBufferPreroll(sr=100, preroll_s=0.1)      # max_pre = 10 muestras
rb.push(np.full(8, 0.11, dtype=np.float32))         # audio ANTES de presionar
rb.iniciar()                                        # snapshot del pre-roll
rb.push(np.full(5, 0.99, dtype=np.float32))         # audio durante la grabación
audio = rb.terminar()
check(np.any(np.isclose(audio, 0.11)), "pre-roll: el audio previo a la señal entra en la captura")
check(np.any(np.isclose(audio, 0.99)), "captura: el audio posterior a la señal también entra")

rb2 = RingBufferPreroll(sr=100, preroll_s=0.1)     # max_pre = 10
rb2.push(np.full(50, 0.22, dtype=np.float32))       # mucho audio viejo
rb2.push(np.full(6, 0.11, dtype=np.float32))        # audio reciente
rb2.iniciar()
a2 = rb2.terminar()
check(np.any(np.isclose(a2, 0.11)) and len(a2) <= 16, "pre-roll recorta lo viejo (ventana ~0.5 s)")


# --- 2. Políticas de texto -------------------------------------------------
print("\n== 2. es_valida / confirmar_voz ==")
check(es_valida("abre la calculadora") and not es_valida("abre") and not es_valida(""),
      "es_valida: >=2 palabras")
check(confirmar_voz("sí") and confirmar_voz("Si.") and confirmar_voz("CONFIRMO") and confirmar_voz("confirmo,"),
      "confirmar_voz: 'sí'/'Si.'/'CONFIRMO'/'confirmo,' -> aprueba")
check(not confirmar_voz("seguro") and not confirmar_voz("") and not confirmar_voz(None)
      and not confirmar_voz("sí bórralo") and not confirmar_voz("no"),
      "confirmar_voz: 'seguro'/vacío/None/'sí bórralo'/'no' -> cancela")


# --- 3. Gate por voz -------------------------------------------------------
print("\n== 3. GATE POR VOZ ==")
DESTRUCTIVA = clas(intent="file_op", action="borrar", target="todo lo de la sandbox", risk="destructivo")

for respuesta, debe_borrar, estado_esp in [
    ("confirmo", True, "gateada-confirmada"),
    ("sí", True, "gateada-confirmada"),
    ("seguro", False, "gateada-cancelada"),
    (None, False, "gateada-cancelada"),      # timeout / silencio
    ("", False, "gateada-cancelada"),
]:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve(); perm = [base]; hist = base / "h.jsonl"
        (base / "k.txt").write_text("k", encoding="utf-8")
        voz = FakeVoz([respuesta])
        clasf = make_clasificar([], DESTRUCTIVA)
        e = atender_voz("borra todo", "borra todo", clasf, voz,
                        base=base, permitidos=perm, delegar_fn=sin_delegar, historial=hist)
        borrado = not (base / "k.txt").exists()
        check(e["estado"] == estado_esp and borrado == debe_borrar and e["canal"] == "voz",
              f"gate voz resp={respuesta!r} -> {estado_esp}, borrado={debe_borrar}")


# --- 4. Clarificación por voz ----------------------------------------------
print("\n== 4. CLARIFICACIÓN POR VOZ ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); perm = [base]; hist = base / "h.jsonl"
    (base / "notas.txt").write_text("n", encoding="utf-8"); (base / "sub").mkdir()
    reglas = [("Aclaración", clas(intent="file_op", action="mover", target="notas.txt",
                                  destination="sub", risk="bajo"))]
    defecto = clas(intent="file_op", action="mover", risk="medio", clarif="¿Qué archivo muevo?")
    voz = FakeVoz(["el archivo notas.txt"])
    e = atender_voz("mueve el archivo a sub", "mueve el archivo a sub",
                    make_clasificar(reglas, defecto), voz,
                    base=base, permitidos=perm, delegar_fn=sin_delegar, historial=hist)
    movido = (base / "sub" / "notas.txt").exists() and not (base / "notas.txt").exists()
    check(e["estado"] == "ejecutada" and movido, "clarificación 1 ciclo -> re-clasifica y ejecuta")
    check(e.get("orden_original") == "mueve el archivo a sub" and e.get("respuesta") == "el archivo notas.txt"
          and e["canal"] == "voz", "clarificación -> log con contexto + canal voz")

with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    siempre = clas(intent="desconocido", action="desconocido", risk="medio", clarif="¿Qué necesitas?")
    voz = FakeVoz(["no sé", "sigo sin saber"])
    e = atender_voz("haz eso", "haz eso", make_clasificar([], siempre), voz,
                    base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist)
    check(e["estado"] == "clarificación-sin-resolver", "doble clarificación -> aborta")

with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); hist = base / "h.jsonl"
    conclarif = clas(intent="file_op", action="mover", risk="medio", clarif="¿Cuál archivo?")
    voz = FakeVoz([None])   # timeout en la aclaración
    e = atender_voz("mueve el archivo", "mueve el archivo", make_clasificar([], conclarif), voz,
                    base=base, permitidos=[base], delegar_fn=sin_delegar, historial=hist)
    check(e["estado"] == "clarificación-sin-resolver", "clarificación sin respuesta (timeout) -> aborta")


# --- 5. LISTA por voz ------------------------------------------------------
print("\n== 5. LISTA POR VOZ ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve(); perm = [base]; hist = base / "h.jsonl"
    voz = FakeVoz([])
    lista = clas(intent="file_op", action="crear", target="hola.txt", content="hi", risk="bajo")
    e = atender_voz("crea hola.txt", "crea hola punto txt", make_clasificar([], lista), voz,
                    base=base, permitidos=perm, delegar_fn=sin_delegar, historial=hist)
    check(e["estado"] == "ejecutada" and (base / "hola.txt").exists(), "LISTA voz -> ejecuta")
    check(e["canal"] == "voz" and e["transcripcion_cruda"] == "crea hola punto txt",
          "LISTA voz -> log con canal + transcripcion_cruda")
    check(len(voz.dichos) == 1 and "Listo" in voz.dichos[0], "LISTA voz -> habla un resultado corto")


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print("   -", f)
else:
    print("PASS: pipeline de voz (pre-roll, gate, clarificación, dispatch) correcto.")
sys.exit(0 if not fallos else 1)
