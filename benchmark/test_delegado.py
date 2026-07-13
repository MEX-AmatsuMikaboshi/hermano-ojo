r"""Pruebas del adaptador de delegación (router/delegado.py) y su cableado en el CLI
(router/cli.py), sin depender de red: el SDK y el clasificador se inyectan mockeados.

Bloques:
  1. POLÍTICA DE PERMISOS: evaluar_permiso + callback can_use_tool (dentro/fuera/red).
  2. CONSTRUCCIÓN DE INVOCACIÓN: construir_opciones (cwd, setting_sources, callback).
  3. DELEGAR con SDK mockeado: éxito, is_error, timeout, excepción del CLI -> el caller
     recibe delegada-error y nunca se cuelga ni lanza.
  4. CLI: intent claude_code en LISTA y bajo gate (cancelado no delega; confirmado delega).
  5. CLARIFICACIÓN: ciclo completo (pregunta -> respuesta -> re-clasificación) y el caso
     de doble clarificación -> aborta.
"""
import sys
import json
import asyncio
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "router"))
from schema import Clasificacion, Params
from delegado import (evaluar_permiso, politica_permisos, construir_opciones,
                      delegar, ResultadoDelegado)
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


# --- Mocks del SDK (duck typing por nombre de clase) -----------------------
class TextBlock:
    def __init__(self, text): self.text = text

class AssistantMessage:
    def __init__(self, content): self.content = content

class ResultMessage:
    def __init__(self, result, is_error=False, num_turns=1, total_cost_usd=0.01,
                 permission_denials=None, errors=None):
        self.result = result; self.is_error = is_error; self.num_turns = num_turns
        self.total_cost_usd = total_cost_usd; self.permission_denials = permission_denials
        self.errors = errors


def make_query(mensajes):
    async def q(*, prompt, options):
        for m in mensajes:
            yield m
    return q


# --- 1. Política de permisos ----------------------------------------------
print("== 1. POLÍTICA DE PERMISOS ==")
with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as fuera:
    sandbox = Path(td).resolve()
    perm = [sandbox]
    afuera = Path(fuera).resolve() / "x.txt"

    ok, _ = evaluar_permiso("Write", {"file_path": str(sandbox / "a.txt")}, sandbox, perm)
    check(ok, "Write dentro del sandbox -> permitido")
    ok, _ = evaluar_permiso("Edit", {"file_path": str(sandbox / "sub" / "b.txt")}, sandbox, perm)
    check(ok, "Edit en subruta del sandbox -> permitido")
    ok, motivo = evaluar_permiso("Write", {"file_path": str(afuera)}, sandbox, perm)
    check(not ok and "fuera" in motivo, "Write fuera del sandbox -> denegado")
    ok, _ = evaluar_permiso("Read", {"file_path": r"C:\Windows\system.ini"}, sandbox, perm)
    check(not ok, "Read a ruta absoluta fuera -> denegado")
    ok, _ = evaluar_permiso("Bash", {"command": "ls -la"}, sandbox, perm)
    check(ok, "Bash sin ruta explícita -> permitido (cwd=sandbox)")
    ok, motivo = evaluar_permiso("WebFetch", {"url": "http://x"}, sandbox, perm)
    check(not ok and "politica" in motivo, "WebFetch (red) -> denegado (fuera de política)")
    ok, _ = evaluar_permiso("WebSearch", {"query": "x"}, sandbox, perm)
    check(not ok, "WebSearch (red) -> denegado")

    # callback async del SDK
    cb = politica_permisos(sandbox, perm)
    r_ok = asyncio.run(cb("Write", {"file_path": str(sandbox / "a.txt")}, None))
    r_no = asyncio.run(cb("Write", {"file_path": str(afuera)}, None))
    r_web = asyncio.run(cb("WebFetch", {"url": "http://x"}, None))
    check(r_ok.behavior == "allow", "callback: dentro -> allow")
    check(r_no.behavior == "deny" and r_no.message, "callback: fuera -> deny con motivo")
    check(r_web.behavior == "deny", "callback: red -> deny")

    # al_denegar (Fase 3 · S3): observador de denegaciones; NO altera la política
    avisos = []
    cb2 = politica_permisos(sandbox, perm, al_denegar=lambda t, m: avisos.append((t, m)))
    asyncio.run(cb2("Write", {"file_path": str(sandbox / "a.txt")}, None))
    r_den = asyncio.run(cb2("WebFetch", {"url": "http://x"}, None))
    check(r_den.behavior == "deny" and avisos == [("WebFetch", r_den.message)],
          "al_denegar: se avisa SOLO al denegar, con herramienta y motivo")

    def observador_roto(t, m):
        raise RuntimeError("el aviso truena")
    cb3 = politica_permisos(sandbox, perm, al_denegar=observador_roto)
    r_rota = asyncio.run(cb3("WebSearch", {"query": "x"}, None))
    check(r_rota.behavior == "deny",
          "al_denegar que lanza NO rompe la denegación (política intacta)")


# --- 2. Construcción de la invocación --------------------------------------
print("\n== 2. CONSTRUCCIÓN DE INVOCACIÓN ==")
with tempfile.TemporaryDirectory() as td:
    sandbox = Path(td).resolve()
    opts = construir_opciones(sandbox, [sandbox], model=None, max_turns=7)
    check(Path(opts.cwd) == sandbox, "opciones: cwd = sandbox")
    check(opts.setting_sources == [], "opciones: setting_sources=[] (no hereda settings del usuario)")
    check(opts.can_use_tool is not None, "opciones: can_use_tool cableado (autoridad de permisos)")
    check(opts.permission_mode == "default", "opciones: permission_mode=default")
    check(opts.max_turns == 7, "opciones: max_turns propagado")


# --- 3. delegar con SDK mockeado -------------------------------------------
print("\n== 3. DELEGAR (SDK mockeado, sin red) ==")
with tempfile.TemporaryDirectory() as td:
    sandbox = Path(td).resolve()

    exito = make_query([
        AssistantMessage([TextBlock("creé el archivo")]),
        ResultMessage("Listo: creé script.py", is_error=False, num_turns=3),
    ])
    rd = delegar("crea un script", cwd=sandbox, permitidos=[sandbox], query_fn=exito)
    check(rd.ok and rd.estado == "delegada-ejecutada" and "script" in rd.resumen,
          "delegar éxito -> delegada-ejecutada con resumen")
    check(rd.detalles.get("num_turns") == 3, "delegar éxito -> detalles.num_turns")

    err = make_query([ResultMessage("algo falló", is_error=True, errors=["boom"])])
    rd = delegar("haz algo", cwd=sandbox, permitidos=[sandbox], query_fn=err)
    check(not rd.ok and rd.estado == "delegada-error", "delegar is_error -> delegada-error")

    async def lento(*, prompt, options):
        await asyncio.sleep(1.0)
        yield ResultMessage("tarde")
    rd = delegar("tarea larga", cwd=sandbox, permitidos=[sandbox], timeout=0.2, query_fn=lento)
    check(not rd.ok and rd.detalles.get("timeout"), "delegar timeout -> delegada-error (no cuelga)")

    async def revienta(*, prompt, options):
        raise RuntimeError("CLI caido")
        yield  # pragma: no cover  (lo hace async generator)
    rd = delegar("tarea", cwd=sandbox, permitidos=[sandbox], query_fn=revienta)
    check(not rd.ok and rd.estado == "delegada-error" and "RuntimeError" in rd.resumen,
          "delegar excepción del CLI -> delegada-error capturado")


# --- 4. CLI: delegación en LISTA y bajo gate -------------------------------
print("\n== 4. CLI: intent claude_code ==")

def make_delegar(registro, ok=True, estado="delegada-ejecutada", resumen="hecho"):
    def fake(orden, cwd=None, permitidos=None, **kw):
        registro.append(orden)
        return ResultadoDelegado(ok, estado, resumen, {"num_turns": 2})
    return fake

with tempfile.TemporaryDirectory() as td:
    sandbox = Path(td).resolve()
    hist = Path(td) / "h.jsonl"

    # LISTA claude_code -> delega
    reg = []
    e = cli.procesar(clas(intent="claude_code", action="programar", risk="bajo"),
                     "crea un script python", base=sandbox, permitidos=[sandbox],
                     historial=hist, delegar_fn=make_delegar(reg))
    check(e["estado"] == "delegada-ejecutada" and len(reg) == 1, "LISTA claude_code -> delega")
    check(e.get("delegado", {}).get("num_turns") == 2, "LISTA claude_code -> detalles de delegación en log")

    # LISTA claude_code con error del delegado
    e = cli.procesar(clas(intent="claude_code", action="analizar", risk="bajo"),
                     "analiza el repo", base=sandbox, permitidos=[sandbox], historial=hist,
                     delegar_fn=make_delegar([], ok=False, estado="delegada-error", resumen="fallo"))
    check(e["estado"] == "delegada-error" and e["error"] == "fallo", "LISTA claude_code error -> delegada-error")

    # GATEADA (destructivo) claude_code, cancelado -> NO delega
    reg = []
    e = cli.procesar(clas(intent="claude_code", action="borrar", risk="destructivo"),
                     "borra y reescribe el módulo", leer=lambda _: "no",
                     base=sandbox, permitidos=[sandbox], historial=hist,
                     delegar_fn=make_delegar(reg))
    check(e["estado"] == "gateada-cancelada" and reg == [], "gate+claude_code cancelado -> NO delega")

    # GATEADA (destructivo) claude_code, confirmado -> delega
    reg = []
    e = cli.procesar(clas(intent="claude_code", action="borrar", risk="destructivo"),
                     "borra y reescribe el módulo", leer=lambda _: "si",
                     base=sandbox, permitidos=[sandbox], historial=hist,
                     delegar_fn=make_delegar(reg))
    check(e["estado"] == "delegada-ejecutada" and len(reg) == 1, "gate+claude_code confirmado -> delega")


# --- 5. Ciclo de clarificación ---------------------------------------------
print("\n== 5. CLARIFICACIÓN (clasificador mockeado) ==")

def make_clasificar(reglas, defecto):
    """reglas: lista de (subcadena, Clasificacion). Devuelve (clasificacion, latencia)."""
    def f(texto):
        for sub, c in reglas:
            if sub in texto:
                return c, 1.0
        return defecto, 1.0
    return f

# 5a. Ciclo que resuelve: pide aclaración -> respuesta -> re-clasifica a orden ejecutable
with tempfile.TemporaryDirectory() as td:
    sandbox = Path(td).resolve()
    (sandbox / "notas.txt").write_text("n", encoding="utf-8")
    (sandbox / "sub").mkdir()
    hist = Path(td) / "h.jsonl"

    reglas = [
        ("Aclaración", clas(intent="file_op", action="mover", target="notas.txt",
                            destination="sub", risk="bajo")),   # texto enriquecido
    ]
    defecto = clas(intent="file_op", action="mover", risk="medio",
                   clarif="¿Qué archivo quieres mover?")          # orden original
    clasificar_fn = make_clasificar(reglas, defecto)

    e = cli.atender("mueve el archivo a sub", clasificar_fn, leer=lambda _: "notas.txt",
                    base=sandbox, permitidos=[sandbox], historial=hist)
    movido = (sandbox / "sub" / "notas.txt").exists() and not (sandbox / "notas.txt").exists()
    check(e["estado"] == "ejecutada" and movido, "clarificación resuelta -> re-clasifica y ejecuta")
    check(e.get("orden_original") == "mueve el archivo a sub" and e.get("respuesta") == "notas.txt",
          "clarificación resuelta -> log con orden_original/pregunta/respuesta")

# 5b. Doble clarificación -> aborta
with tempfile.TemporaryDirectory() as td:
    sandbox = Path(td).resolve()
    hist = Path(td) / "h.jsonl"
    # cualquier texto -> clarificación (incluye el enriquecido)
    siempre = clas(intent="desconocido", action="desconocido", risk="medio",
                   clarif="¿Qué necesitas exactamente?")
    clasificar_fn = make_clasificar([], siempre)

    e = cli.atender("haz eso que te dije", clasificar_fn, leer=lambda _: "no sé",
                    base=sandbox, permitidos=[sandbox], historial=hist)
    check(e["estado"] == "clarificación-sin-resolver", "doble clarificación -> aborta (un solo ciclo)")
    check(e.get("orden_original") == "haz eso que te dije", "abortada -> log con contexto del ciclo")


# --- Veredicto -------------------------------------------------------------
print("\n" + "=" * 60)
if fallos:
    print(f"FAIL: {len(fallos)} fallo(s):")
    for f in fallos:
        print(f"   - {f}")
else:
    print("PASS: delegación + política de permisos + clarificación correctos.")
sys.exit(0 if not fallos else 1)
