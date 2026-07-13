r"""Pruebas del ejecutor system acotado (router/sistema.py, router/config.py).

Sin abrir apps reales: `abrir_app`/`ejecutar_system` aceptan un `lanzador` inyectable.
  1. resolver_app: alias -> ejecutable, artículo inicial, app fuera -> AppNoPermitida.
  2. abrir_app: dentro -> ejecutada (lanzador llamado); fuera -> rechazada (no llamado);
     error de lanzamiento -> rechazada.
  3. ejecutar_system: abrir -> ejecuta; acción no soportada -> estado no-soportada.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from schema import Clasificacion, Params
from config import resolver_app, AppNoPermitida, APLICACIONES_PERMITIDAS
from sistema import abrir_app, ejecutar_system

fallos = []


def check(cond, etiqueta):
    print(f"  {'OK ' if cond else 'MAL'} | {etiqueta}")
    if not cond:
        fallos.append(etiqueta)


def clas(intent="system", action="abrir", target=None):
    return Clasificacion(intent=intent, action=action,
                         params=Params(target=target), risk="bajo", confidence=0.9)


# --- 1. resolver_app -------------------------------------------------------
print("== 1. resolver_app ==")
check(resolver_app("bloc de notas") == "notepad.exe", "'bloc de notas' -> notepad.exe")
check(resolver_app("calculadora") == "calc.exe", "'calculadora' -> calc.exe")
check(resolver_app("El Bloc De Notas") == "notepad.exe", "normaliza mayúsculas/espacios")
check(resolver_app("el explorador") == "explorer.exe", "quita artículo inicial 'el'")
try:
    resolver_app("photoshop")
    check(False, "app fuera de lista -> debe levantar AppNoPermitida")
except AppNoPermitida:
    check(True, "'photoshop' fuera de lista -> AppNoPermitida")
try:
    resolver_app("")
    check(False, "vacío -> debe levantar AppNoPermitida")
except AppNoPermitida:
    check(True, "'' -> AppNoPermitida")


# --- 1b. Matching difuso de apps (Fase 3 · Sesión 3) ------------------------
# Alias fonéticos de errores comunes de STT + difflib con umbral conservador.
# SOLO mapea HACIA la lista blanca; en la duda, rechaza.
print("\n== 1b. matching difuso ==")
check(resolver_app("blog de notas") == "notepad.exe",
      "'blog de notas' (error STT) -> notepad.exe (alias fonético)")
check(resolver_app("el blog de notas") == "notepad.exe",
      "'el blog de notas' -> notepad.exe (artículo + fonético)")
check(resolver_app("bloque de notas") == "notepad.exe", "'bloque de notas' -> notepad.exe")
check(resolver_app("notepat") == "notepad.exe", "'notepat' (typo STT) -> notepad.exe (difflib)")
check(resolver_app("calculadors") == "calc.exe", "'calculadors' -> calc.exe (difflib)")
check(resolver_app("Calculadóra") == "calc.exe", "acentos raros del STT se normalizan")

for parecida in ("wordpad", "notion", "notas", "spotify", "excel", "explorador web"):
    try:
        exe = resolver_app(parecida)
        check(False, f"'{parecida}' (fuera de lista) NO debe resolver (dio {exe})")
    except AppNoPermitida:
        check(True, f"'{parecida}' con nombre parecido/fuera de lista -> rechazada")


# --- 2. abrir_app (lanzador inyectado) -------------------------------------
print("\n== 2. abrir_app ==")
llamadas = []
def spy(exe):
    llamadas.append(exe)

r = abrir_app("bloc de notas", lanzador=spy)
check(r.ok and r.estado == "ejecutada" and llamadas == ["notepad.exe"],
      "abrir app permitida -> ejecutada, lanzador recibe el ejecutable")

llamadas.clear()
r = abrir_app("spotify", lanzador=spy)
check(not r.ok and r.estado == "rechazada" and llamadas == [],
      "abrir app fuera de lista -> RECHAZADA, NO se lanza nada")

def lanzador_falla(exe):
    raise OSError("no se encontró el ejecutable")
r = abrir_app("calc", lanzador=lanzador_falla)
check(not r.ok and r.estado == "rechazada", "error de lanzamiento -> rechazada (no lanza excepción)")


# --- 3. ejecutar_system ----------------------------------------------------
print("\n== 3. ejecutar_system ==")
llamadas.clear()
r = ejecutar_system(clas(action="abrir", target="calculadora"), lanzador=spy)
check(r.ok and r.estado == "ejecutada" and llamadas == ["calc.exe"], "system abrir -> ejecuta")

llamadas.clear()
r = ejecutar_system(clas(action="abre", target="paint"), lanzador=spy)
check(r.ok and llamadas == ["mspaint.exe"], "sinónimo 'abre' -> ejecuta")

r = ejecutar_system(clas(action="subir", target="volumen"), lanzador=spy)
check(not r.ok and r.estado == "no-soportada", "system 'subir volumen' -> no-soportada")
r = ejecutar_system(clas(action="apagar", target="computadora"), lanzador=spy)
check(not r.ok and r.estado == "no-soportada", "system 'apagar' -> no-soportada")


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print(f"   - {f}")
else:
    print("PASS: ejecutor system acotado correcto.")
sys.exit(0 if not fallos else 1)
