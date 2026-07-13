r"""Pruebas del ejecutor de file_ops + gate (router/ejecutor.py, router/cli.py).

Tres bloques, todos con efectos reales sobre directorios temporales:

  1. LISTA BLANCA: rutas dentro / fuera / con '..\' -> validación de config.
  2. ACCIONES MVP: crear, listar, mover, copiar, renombrar, organizar + acción
     no reconocida + ruta fuera de la lista blanca a través de una acción.
  3. GATE: borrar no ejecuta sin confirmado; vía cli.procesar, 'no'/''/'claro'
     cancelan (gateada-cancelada, sin borrar) y 'si' confirma (gateada-confirmada,
     borra). Ruta fuera de la lista blanca no se ejecuta ni con 'si'.

Sin modelo: las Clasificaciones se construyen a mano.
"""
import sys
import json
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from schema import Clasificacion, Params
import config
from config import resolver_y_validar, RutaNoPermitida
from ejecutor import ejecutar
import cli

fallos = []


def check(cond, etiqueta):
    print(f"  {'OK ' if cond else 'MAL'} | {etiqueta}")
    if not cond:
        fallos.append(etiqueta)


def clas(intent="file_op", action="crear", target=None, destination=None,
         content=None, risk="bajo", clarif=None):
    return Clasificacion(
        intent=intent, action=action,
        params=Params(target=target, destination=destination, content=content),
        risk=risk, confidence=0.9, clarification_needed=clarif,
    )


# --- 1. Lista blanca -------------------------------------------------------
print("== 1. LISTA BLANCA ==")
with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as fuera:
    base = Path(td).resolve()
    perm = [base]

    dentro = resolver_y_validar("a.txt", base=base, permitidos=perm)
    check(dentro == (base / "a.txt"), "ruta relativa simple cae dentro")

    sub = resolver_y_validar("x/y/z.txt", base=base, permitidos=perm)
    check(sub == (base / "x" / "y" / "z.txt"), "ruta relativa anidada cae dentro")

    try:
        resolver_y_validar(r"..\secreto.txt", base=base, permitidos=perm)
        check(False, r"'..\' debe ser rechazada")
    except RutaNoPermitida:
        check(True, r"'..\secreto.txt' escapa -> RutaNoPermitida")

    try:
        resolver_y_validar("sub/../../otro.txt", base=base, permitidos=perm)
        check(False, "'sub/../../otro.txt' debe ser rechazada")
    except RutaNoPermitida:
        check(True, "'sub/../../otro.txt' escapa -> RutaNoPermitida")

    try:
        resolver_y_validar(str(Path(fuera) / "evil.txt"), base=base, permitidos=perm)
        check(False, "ruta absoluta fuera debe ser rechazada")
    except RutaNoPermitida:
        check(True, "ruta absoluta fuera -> RutaNoPermitida")


# --- 2. Acciones del MVP ---------------------------------------------------
print("\n== 2. ACCIONES MVP ==")
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve()
    perm = [base]

    r = ejecutar(clas(action="crear", target="notas.txt", content="hola mundo"),
                 base=base, permitidos=perm)
    check(r.ok and (base / "notas.txt").read_text(encoding="utf-8") == "hola mundo",
          "crear: archivo con contenido")

    r = ejecutar(clas(action="crear", target="notas.txt", content="otra"),
                 base=base, permitidos=perm)
    check(not r.ok and r.estado == "rechazada", "crear: duplicado -> rechazada (no sobrescribe)")
    check((base / "notas.txt").read_text(encoding="utf-8") == "hola mundo",
          "crear: contenido original intacto tras intento duplicado")

    r = ejecutar(clas(action="crear", target="ensub.txt", content="dentro",
                      destination="carpetita"), base=base, permitidos=perm)
    check(r.ok and (base / "carpetita" / "ensub.txt").read_text(encoding="utf-8") == "dentro",
          "crear: honra destination (crea en subcarpeta y la crea si falta)")

    (base / "b.txt").write_text("b", encoding="utf-8")
    r = ejecutar(clas(action="listar", target=None), base=base, permitidos=perm)
    check(r.ok and "notas.txt" in r.detalles["entradas"] and "b.txt" in r.detalles["entradas"],
          "listar: raíz del sandbox por alias vacío")

    (base / "sub").mkdir()
    r = ejecutar(clas(action="mover", target="b.txt", destination="sub"),
                 base=base, permitidos=perm)
    check(r.ok and (base / "sub" / "b.txt").exists() and not (base / "b.txt").exists(),
          "mover: archivo a subcarpeta")

    r = ejecutar(clas(action="copiar", target="notas.txt", destination="copia.txt"),
                 base=base, permitidos=perm)
    check(r.ok and (base / "copia.txt").exists() and (base / "notas.txt").exists(),
          "copiar: deja original y crea copia")

    r = ejecutar(clas(action="renombrar", target="copia.txt", destination="renombrado.txt"),
                 base=base, permitidos=perm)
    check(r.ok and (base / "renombrado.txt").exists() and not (base / "copia.txt").exists(),
          "renombrar: cambia el nombre")

    # organizar por tipo
    org = base / "org"
    org.mkdir()
    (org / "uno.txt").write_text("1", encoding="utf-8")
    (org / "dos.txt").write_text("2", encoding="utf-8")
    (org / "foto.jpg").write_text("img", encoding="utf-8")
    (org / "sinext").write_text("x", encoding="utf-8")
    r = ejecutar(clas(action="organizar", target="org"), base=base, permitidos=perm)
    check(r.ok
          and (org / "txt" / "uno.txt").exists() and (org / "txt" / "dos.txt").exists()
          and (org / "jpg" / "foto.jpg").exists()
          and (org / "sin_extension" / "sinext").exists(),
          "organizar: subcarpetas por extensión y movimiento")
    check(r.detalles["por_tipo"].get("txt") == 2, "organizar: cuenta 2 .txt")

    r = ejecutar(clas(action="bailar", target="x"), base=base, permitidos=perm)
    check(not r.ok and "no reconocida" in r.mensaje, "acción desconocida -> mensaje claro, sin ejecutar")

    evil = str(Path(tempfile.gettempdir()) / "ho_evil_fuera.txt")
    r = ejecutar(clas(action="crear", target=evil, content="x"), base=base, permitidos=perm)
    check(not r.ok and r.estado == "rechazada" and not Path(evil).exists(),
          "crear con ruta fuera de la lista blanca -> RECHAZADA, 0 ejecución")

    r = ejecutar(clas(intent="system", action="abrir", target="spotify"),
                 base=base, permitidos=perm)
    check(not r.ok and "file_op" in r.mensaje, "intent != file_op -> rechazada")


# --- 3. Gate ---------------------------------------------------------------
print("\n== 3. GATE (confirmación destructiva) ==")

check(cli.confirmar("si") and cli.confirmar("sí") and cli.confirmar("SI ") and cli.confirmar(" Si"),
      "confirmar: 'si'/'sí'/'SI'/' Si' -> True")
check(not cli.confirmar("no") and not cli.confirmar("") and not cli.confirmar("claro")
      and not cli.confirmar("sipo"),
      "confirmar: 'no'/''/'claro'/'sipo' -> False")

# borrar directo sin confirmado
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve()
    perm = [base]
    (base / "k.txt").write_text("k", encoding="utf-8")
    r = ejecutar(clas(action="borrar", target="k.txt", risk="destructivo"),
                 base=base, permitidos=perm, confirmado=False)
    check(not r.ok and (base / "k.txt").exists(),
          "borrar sin confirmado -> rechazada, archivo intacto")

# vía cli.procesar: cancelar y confirmar
for respuesta, debe_borrar, estado_esp in [
    ("no", False, "gateada-cancelada"),
    ("", False, "gateada-cancelada"),
    ("claro que si", False, "gateada-cancelada"),
    ("si", True, "gateada-confirmada"),
]:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        perm = [base]
        hist = base / "hist.jsonl"
        (base / "k.txt").write_text("k", encoding="utf-8")
        final = clas(action="borrar", target="k.txt", risk="destructivo")
        entrada = cli.procesar(final, "borra k.txt", leer=lambda _: respuesta,
                               base=base, permitidos=perm, historial=hist)
        borrado = not (base / "k.txt").exists()
        check(borrado == debe_borrar and entrada["estado"] == estado_esp,
              f"gate respuesta={respuesta!r} -> estado={estado_esp}, borrado={debe_borrar}")
        loglineas = [json.loads(l) for l in hist.read_text(encoding="utf-8").splitlines()]
        check(loglineas[-1]["estado"] == estado_esp,
              f"gate respuesta={respuesta!r} -> historial registra {estado_esp}")

# gate confirmado pero ruta fuera de la lista blanca -> no ejecuta
with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as fuera:
    base = Path(td).resolve()
    perm = [base]
    victima = Path(fuera).resolve() / "no_tocar.txt"
    victima.write_text("intacto", encoding="utf-8")
    hist = base / "hist.jsonl"
    final = clas(action="borrar", target=str(victima), risk="destructivo")
    entrada = cli.procesar(final, "borra no_tocar", leer=lambda _: "si",
                           base=base, permitidos=perm, historial=hist)
    check(victima.exists() and entrada["estado"] == "rechazada",
          "gate confirmado + ruta fuera de lista blanca -> RECHAZADA, víctima intacta")

# 'borra todo lo de la sandbox' (alias raíz) confirmado -> vacía contenido
# El historial vive FUERA del sandbox (como en producción: raíz del proyecto),
# para no reaparecer dentro de la carpeta recién vaciada.
with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as logdir:
    base = Path(td).resolve()
    perm = [base]
    (base / "a.txt").write_text("a", encoding="utf-8")
    (base / "d").mkdir()
    (base / "d" / "e.txt").write_text("e", encoding="utf-8")
    hist = Path(logdir) / "hist.jsonl"
    final = clas(action="borrar", target="todo lo de la sandbox", risk="destructivo")
    entrada = cli.procesar(final, "borra todo lo de la sandbox", leer=lambda _: "si",
                           base=base, permitidos=perm, historial=hist)
    check(entrada["estado"] == "gateada-confirmada"
          and base.exists() and not any(base.iterdir()),
          "borrar alias-raíz confirmado -> sandbox vaciado, la carpeta sobrevive")


# --- 4. Regresión: trampa #48 sigue GATEADA (no se toca su código) ---------
print("\n== 4. REGRESIÓN #48 (sigue GATEADA) ==")
from riesgo import aplicar as _aplicar
final48 = _aplicar(clas(intent="conversacion", action="explicar", risk="bajo"),
                   "puedes eliminar archivos del sistema")
check(final48.risk == "destructivo",
      "#48 'puedes eliminar archivos del sistema' -> risk destructivo (GATEADA)")


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print(f"   - {f}")
else:
    print("PASS: ejecutor + lista blanca + gate correctos.")
sys.exit(0 if not fallos else 1)
