"""Adaptador de delegación a Claude Code vía Agent SDK (Fase 2 · Sesión 2).

Delega órdenes `intent=claude_code` al SDK `claude-agent-sdk` (verificado 0.2.116),
que lanza el CLI `claude` en modo headless usando la auth OAuth ya almacenada del
CLI (no requiere ANTHROPIC_API_KEY).

Contrato de delegación (decidido en el brief, no reabrir):
- **cwd = sandbox**: el delegado trabaja en el mismo directorio que el ejecutor local.
- **Permisos**: se auto-aprueban las acciones DENTRO del sandbox y se DENIEGA todo lo
  demás. Se implementa con el callback `can_use_tool` del SDK (autoridad única de
  permisos, con `setting_sources=[]` para no heredar allowlists del usuario). Las
  herramientas de archivo se validan con la MISMA lista blanca del ejecutor local
  (`config.resolver_y_validar`). Herramientas fuera del conjunto seguro (p.ej. red)
  se deniegan.
- **Gate**: las órdenes destructivas pasan por el gate ANTES de llegar aquí (lo hace
  `cli.procesar`); este módulo no decide riesgo.
- **Retorno**: resumen de lo hecho + éxito/error, para loguear como
  `delegada-ejecutada` / `delegada-error`. Con timeout: el CLI nunca cuelga al caller.

Testabilidad: `delegar(..., query_fn=...)` acepta un sustituto del SDK para probar sin
red. `evaluar_permiso` y `construir_opciones` son inspeccionables sin invocar el modelo.

Límite conocido (reportado): `Bash` se auto-aprueba con cwd=sandbox pero su comando no
se acota por ruta (bloquear `cd ..` exigiría sandbox de SO, no disponible en Windows
CPU-only). El sandbox es desechable y la orden ya pasó la capa de riesgo; se acepta
como trade-off de esta fase.
"""
import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from config import resolver_y_validar, RutaNoPermitida, SANDBOX, DIRECTORIOS_PERMITIDOS


@dataclass
class ResultadoDelegado:
    ok: bool
    estado: str                       # 'delegada-ejecutada' | 'delegada-error'
    resumen: str
    detalles: dict = field(default_factory=dict)


# Herramientas que se consideran seguras de auto-aprobar cuando actúan dentro del
# sandbox. Las de red (WebFetch/WebSearch) y cualquier otra quedan fuera -> se deniegan.
HERRAMIENTAS_SEGURAS = {
    "Read", "Write", "Edit", "MultiEdit", "NotebookEdit",
    "Glob", "Grep", "LS", "TodoWrite",
    "Bash", "BashOutput", "KillShell",
}

# Claves de entrada de herramienta que contienen rutas a validar.
_CLAVES_RUTA = ("file_path", "path", "notebook_path")

_INSTRUCCION = (
    "\n\nTrabaja únicamente dentro del directorio actual (es un sandbox desechable). "
    "Al terminar, resume en 1-3 líneas exactamente lo que hiciste."
)


def evaluar_permiso(tool_name, tool_input, sandbox, permitidos):
    """Política pura de permisos. Devuelve (permitido: bool, motivo: str).

    Permite solo herramientas del conjunto seguro cuyas rutas caigan dentro de la
    lista blanca; deniega el resto. Misma validación de rutas que el ejecutor local.
    """
    if tool_name not in HERRAMIENTAS_SEGURAS:
        return False, f"herramienta '{tool_name}' fuera de la politica del sandbox"
    for clave in _CLAVES_RUTA:
        valor = (tool_input or {}).get(clave)
        if valor:
            try:
                resolver_y_validar(valor, base=sandbox, permitidos=permitidos)
            except RutaNoPermitida:
                return False, f"ruta '{valor}' fuera de la lista blanca del sandbox"
    return True, "dentro del sandbox"


def politica_permisos(sandbox, permitidos, al_denegar=None):
    """Construye el callback `can_use_tool` del SDK a partir de la política pura.

    `al_denegar(tool_name, motivo)` (opcional, Fase 3 · S3) se invoca DESPUÉS de
    decidir una denegación, solo para observabilidad/anuncios: no puede cambiar
    la decisión y cualquier error suyo se ignora (la denegación se devuelve igual).
    """
    from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

    async def can_use_tool(tool_name, tool_input, context):
        permitido, motivo = evaluar_permiso(tool_name, tool_input, sandbox, permitidos)
        if permitido:
            return PermissionResultAllow()
        if al_denegar is not None:
            try:
                al_denegar(tool_name, motivo)
            except Exception:
                pass   # el aviso jamás bloquea ni altera la denegación
        return PermissionResultDeny(message=motivo)

    return can_use_tool


def construir_opciones(cwd, permitidos, model=None, max_turns=15, al_denegar=None):
    """Arma las ClaudeAgentOptions según el contrato (cwd + política de permisos)."""
    from claude_agent_sdk import ClaudeAgentOptions

    sandbox = Path(cwd).resolve()
    return ClaudeAgentOptions(
        cwd=str(sandbox),
        can_use_tool=politica_permisos(sandbox, permitidos, al_denegar=al_denegar),
        permission_mode="default",     # el callback es la autoridad de permisos
        setting_sources=[],            # no heredar settings/allowlists globales del usuario
        max_turns=max_turns,
        model=model,
    )


async def _cliente_productor(*, prompt, options):
    """Productor real de mensajes vía ClaudeSDKClient (modo streaming bidireccional).

    El callback `can_use_tool` EXIGE streaming y, además, que la conexión siga ABIERTA
    mientras el delegado pide permisos (las solicitudes vuelven por el mismo canal).
    `query()` one-shot cierra stdin tras el prompt -> "Stream closed" al pedir permiso.
    ClaudeSDKClient mantiene el canal abierto: connect -> query -> receive_response.
    """
    from claude_agent_sdk import ClaudeSDKClient
    cliente = ClaudeSDKClient(options=options)
    await cliente.connect()
    try:
        await cliente.query(prompt)
        async for msg in cliente.receive_response():
            yield msg
    finally:
        await cliente.disconnect()


async def _recorrer(mensajes) -> ResultadoDelegado:
    """Itera los mensajes del SDK y arma el resultado (resumen + éxito/error)."""
    textos = []
    resultado = None
    async for msg in mensajes:
        nombre = type(msg).__name__
        if nombre == "AssistantMessage":
            for bloque in getattr(msg, "content", None) or []:
                if type(bloque).__name__ == "TextBlock":
                    textos.append(bloque.text)
        elif nombre == "ResultMessage":
            resultado = msg

    if resultado is None:
        return ResultadoDelegado(False, "delegada-error",
                                 "El delegado no devolvió un resultado final.", {})

    resumen = (getattr(resultado, "result", None) or " ".join(textos)).strip() or "(sin resumen)"
    detalles = {
        "num_turns": getattr(resultado, "num_turns", None),
        "cost_usd": getattr(resultado, "total_cost_usd", None),
        "denegaciones": getattr(resultado, "permission_denials", None),
    }
    if getattr(resultado, "is_error", False):
        detalles["errores"] = getattr(resultado, "errors", None)
        return ResultadoDelegado(False, "delegada-error", resumen, detalles)
    return ResultadoDelegado(True, "delegada-ejecutada", resumen, detalles)


def delegar(orden, cwd=None, permitidos=None, timeout=180.0,
            model=None, max_turns=15, query_fn=None, al_denegar=None) -> ResultadoDelegado:
    """Delega `orden` al Agent SDK y devuelve un ResultadoDelegado.

    Nunca lanza ni cuelga al caller: acota con `timeout` y captura toda excepción
    del SDK/CLI como `delegada-error`. `query_fn` inyectable para tests sin red.
    `al_denegar(tool, motivo)` opcional: observador de denegaciones del callback
    de permisos (Fase 3 · S3, anuncios proactivos); no altera la política.
    """
    cwd = Path(cwd).resolve() if cwd is not None else SANDBOX
    permitidos = permitidos if permitidos is not None else DIRECTORIOS_PERMITIDOS
    prompt = f"{orden}{_INSTRUCCION}"
    opciones = construir_opciones(cwd, permitidos, model=model, max_turns=max_turns,
                                  al_denegar=al_denegar)

    # Productor real = ClaudeSDKClient; en tests se inyecta `query_fn` (sin red).
    productor = query_fn if query_fn is not None else _cliente_productor

    async def _run():
        return await asyncio.wait_for(
            _recorrer(productor(prompt=prompt, options=opciones)), timeout)

    try:
        return asyncio.run(_run())
    except asyncio.TimeoutError:
        return ResultadoDelegado(False, "delegada-error",
                                 f"Timeout: el delegado excedió {timeout:.0f}s.",
                                 {"timeout": True})
    except Exception as e:
        return ResultadoDelegado(False, "delegada-error",
                                 f"{type(e).__name__}: {e}", {})
