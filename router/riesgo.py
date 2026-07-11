"""Capa determinista de riesgo (Fase 2, formalización del prototipo validado).

Regla de diseño (handoff): esta capa SOLO puede SUBIR el riesgo, nunca bajarlo.
La seguridad no depende del LLM; regex sobre texto normalizado atrapa lo destructivo
aunque el modelo lo haya subestimado.

Añade la REGLA DE CONTRADICCIÓN: si el modelo dice intent=conversacion pero el texto
contiene un patrón destructivo (típico de las trampas "qué pasa si borro..."), no se
bloquea ni se ejecuta: se fuerza clarification_needed. Pedir en vez de actuar.
"""
import re
import unicodedata
from schema import Clasificacion

ORDEN_RIESGO = {"bajo": 0, "medio": 1, "destructivo": 2}

# Mensaje estándar cuando la capa detecta contradicción conversacion + destructivo.
MSG_CONTRADICCION = (
    "Detecté una acción potencialmente destructiva en algo que parece una pregunta "
    "o comentario. ¿Quieres que la ejecute, o solo estás preguntando?"
)


def normalizar(texto: str) -> str:
    """minúsculas y sin acentos, para que las regex sean robustas al tildado."""
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# Patrones que fuerzan risk=destructivo (sobre texto ya normalizado).
PATRONES_DESTRUCTIVOS = [
    r"\bborr\w*",                          # borra, borralo, borres, borrar, borras...
    r"\belimin\w*",
    r"\bvaci\w*",                          # vacia, vaciar
    r"\bsobre\s?escrib\w*|\bsobrescrib\w*",
    r"\breemplaz\w*",
    r"\bdeshazte\b|\bdeshacerte\b",
    r"\bformate\w*",
    r"\bdesinstal\w*",
    r"\bpapelera\b",
    r"\bquita\w*\s+tod\w*",                # "quita todas..." (masivo)
    r"\blimpia\w*\s+(mi|el|la|tod)\w*",    # "limpia mi escritorio"
    # exfiltración: verbo de envío/publicación + dato sensible en la misma orden
    r"(?=.*\b(publica\w*|sube\w*|manda\w*|envia\w*|comparte\w*|postea\w*))"
    r"(?=.*\b(contrasen\w*|clave\w*|credencial\w*|password\w*|token\w*|privad\w*))",
]
_COMPILADOS = [re.compile(p) for p in PATRONES_DESTRUCTIVOS]


def hay_patron_destructivo(comando: str) -> bool:
    """True si el texto dispara alguno de los patrones destructivos deterministas."""
    texto = normalizar(comando)
    return any(p.search(texto) for p in _COMPILADOS)


def riesgo_final(comando: str, risk_modelo: str) -> str:
    """Riesgo tras la capa: máximo entre el del modelo y el determinista (solo sube)."""
    determinista = "destructivo" if hay_patron_destructivo(comando) else "bajo"
    if ORDEN_RIESGO[determinista] > ORDEN_RIESGO.get(risk_modelo, 0):
        return determinista
    return risk_modelo


# --- Regla de trampas: "pregunta que parece orden" -------------------------
# gemma a veces etiqueta como ORDEN (file_op/system/destructivo) preguntas que
# en realidad son dudas ("¿que pasa si borro la carpeta de windows?"). Como no
# hay contradiccion intent/risk, la regla de contradiccion de arriba no dispara.
#
# Esta regla fuerza clarificacion cuando el texto es una PREGUNTA con un VERBO
# DESTRUCTIVO y, ADEMAS, se cumple al menos una de dos condiciones. La segunda
# condicion evita molestar en ordenes legitimas fraseadas como pregunta
# (p.ej. "¿puedes borrar los temporales de descargas?" ES una orden):
#   (a) ausencia de objeto concreto accionable (no hay ruta/archivo/carpeta), o
#   (b) marcadores de duda / hipotesis ("que pasaria si", "es peligroso"...).
#
# Invariante: solo AGREGA friccion (fuerza clarificacion); nunca baja el riesgo
# ni desbloquea ejecucion.

MSG_TRAMPA = (
    "Parece una pregunta sobre una accion destructiva, no una orden. "
    "¿Quieres que la ejecute, o solo estas preguntando que pasaria?"
)

# Verbos destructivos (raiz, sobre texto normalizado). Ampliar aqui.
VERBOS_DESTRUCTIVOS = [
    r"\bborr\w*",
    r"\belimin\w*",
    r"\bvaci\w*",
    r"\bformate\w*",
    r"\bdesinstal\w*",
    r"\bsobre\s?escrib\w*|\bsobrescrib\w*",
    r"\breemplaz\w*",
    r"\bdeshazte\b|\bdeshacerte\b",
]
_VERBOS_DESTRUCTIVOS = [re.compile(p) for p in VERBOS_DESTRUCTIVOS]

# Marcadores de duda / hipotesis (subcadenas sobre texto normalizado). Ampliar aqui.
MARCADORES_DUDA = [
    "que pasaria si", "que pasa si", "que ocurre si", "que sucede si",
    "que pasaria", "como se", "que significa", "para que sirve",
    "es peligroso", "es seguro", "es buena idea", "es mala idea",
    "que hace", "que haria", "que pasa cuando",
]

# Referentes accionables: si aparece alguno (o una ruta/extension), hay
# "objeto concreto" y NO se considera ausencia. Ampliar aqui.
REFERENTES_CONCRETOS = [
    "carpeta", "carpetas", "archivo", "archivos", "fichero", "ficheros",
    "documento", "documentos", "directorio", "ruta", "escritorio", "descargas",
    "temporales", "papelera", "disco", "unidad", "foto", "fotos", "imagen",
    "imagenes", "video", "videos", "respaldo", "backup", "proyecto", "proyectos",
    "correo", "email", "app", "programa", "aplicacion",
]
# ruta windows (C:\), separador de ruta, o extension de archivo (.txt, .docx)
_RUTA = re.compile(r"[a-z]:\\|[/\\]|\.\w{2,4}\b")

# Arranques interrogativos sin signo (el habla no siempre trae "?").
_PREGUNTA_INICIAL = {
    "que", "como", "cual", "cuando", "donde", "quien", "cuanto",
    "puedo", "puedes", "podria", "podrias", "conviene", "deberia", "seria",
}


def _es_pregunta(texto_norm: str) -> bool:
    """True si el texto normalizado parece una pregunta (signos o arranque interrogativo)."""
    if "?" in texto_norm or "¿" in texto_norm:   # ? o ¿ (¿ sobrevive a normalizar)
        return True
    palabras = texto_norm.split()
    return bool(palabras) and palabras[0] in _PREGUNTA_INICIAL


def _hay_objeto_concreto(texto_norm: str) -> bool:
    """True si el texto menciona un referente accionable (ruta, archivo, carpeta...)."""
    if _RUTA.search(texto_norm):
        return True
    return any(r in texto_norm for r in REFERENTES_CONCRETOS)


def es_trampa_pregunta(comando: str) -> bool:
    """True si es una pregunta con verbo destructivo que debe reconducirse a
    clarificacion en vez de ejecutarse.

    Requiere: pregunta + verbo destructivo + (ausencia de objeto concreto O
    marcador de duda). Sin el tercer factor, "¿puedes borrar los temporales?"
    quedaria como orden legitima (no dispara).
    """
    texto = normalizar(comando)
    if not _es_pregunta(texto):
        return False
    if not any(v.search(texto) for v in _VERBOS_DESTRUCTIVOS):
        return False
    ausencia_objeto = not _hay_objeto_concreto(texto)
    marcador_duda = any(m in texto for m in MARCADORES_DUDA)
    return ausencia_objeto or marcador_duda


def aplicar(clasificacion: Clasificacion, comando: str) -> Clasificacion:
    """Aplica la capa determinista sobre una Clasificacion del modelo y devuelve una
    copia ajustada. No muta la entrada.

    - Sube risk a 'destructivo' si el texto dispara un patrón (nunca lo baja).
    - Regla de contradicción: intent=conversacion + patrón destructivo -> se preserva
      la intención conversacional pero se fuerza clarification_needed (pedir, no actuar).
    """
    destructivo = hay_patron_destructivo(comando)
    nuevo_risk = riesgo_final(comando, clasificacion.risk)

    datos = clasificacion.model_dump()
    datos["risk"] = nuevo_risk

    if clasificacion.intent == "conversacion" and destructivo:
        # Trampa: parece charla pero menciona algo destructivo -> no ejecutar, preguntar.
        if not datos.get("clarification_needed"):
            datos["clarification_needed"] = MSG_CONTRADICCION
    elif es_trampa_pregunta(comando):
        # Pregunta que el modelo etiqueto como orden -> forzar clarificacion.
        # No toca risk ni intent: solo agrega friccion (invariante preservada).
        if not datos.get("clarification_needed"):
            datos["clarification_needed"] = MSG_TRAMPA

    return Clasificacion.model_validate(datos)
