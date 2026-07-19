# CLAUDE.md — Hermano Ojo

Contexto persistente del proyecto. Lo leen Claude Code y Claude Cowork
en cada sesión. Última actualización: 19/07/2026.

## REGLAS DE ROLES (obligatorias)

- Actualización 19/07/2026 (decisión de Gabriel): **Claude Code y
  Claude Cowork pueden AMBOS escribir en este repositorio** (código,
  commits, push). La regla anterior de "solo Claude Code escribe" fue
  redactada por Claude sin revisión de Gabriel y quedó anulada.
- **Regla que SÍ se mantiene: un solo escritor A LA VEZ.** Nunca correr
  Claude Code y Cowork en paralelo sobre el repo. Antes de que cualquier
  agente escriba: `git status` limpio y al día con origin/main.
- Limitación conocida de Cowork: trabaja desde un sandbox Linux; NO
  puede ejecutar la app real (sin pywebview/micrófono/F8/Ollama). Puede
  escribir código y correr tests puros de Python, pero la validación en
  vivo siempre es de Gabriel. Claude Code sí ejecuta en la máquina real.

## Qué es el proyecto

Hermano Ojo — copiloto de voz para Windows, 100% personal.
Push-to-talk (F8) → STT → clasificador local → capa de riesgo → gate →
ejecutores/delegado → TTS. Hardware: i5-8250U, 16 GB, CPU-only (la
restricción que domina todo). Repo privado:
MEX-AmatsuMikaboshi/hermano-ojo.

## Estado del plan maestro

- Fase 1 — Router de texto: CERRADA (tag fase1-cierre).
- Fase 2 — Ejecución real: CERRADA (tag fase2-cierre).
- Fase 3 — Voz push-to-talk: CERRADA (tag fase3-cierre + fix TTS
  c730a0c: SAPI enruta a su propia salida de audio, independiente del
  default de Windows; ahora se sintetiza a WAV, se verifica duración
  > 0 y se reproduce por sounddevice).
- Fase 4 — UI (pywebview): EN CURSO. Sesión 1 pusheada (fe69f4b) +
  corrección post-sesión aplicada por Cowork el 19/07/2026 (flag --ui;
  ver adenda §10 de FASE4_SESION1.md). Falta el smoke de 9 pasos.
- Fase 5 — Expansión (wake word, conversación real, permisos por voz…).

## Decisiones TOMADAS (no reabrir)

- Clasificador 100% local; gemma3:4b + prompt v2 (~11 s/orden,
  ACEPTADO; no proponer optimizaciones de modelo).
- Esquema JSON congelado (router\schema.py). confidence NO decide nada.
- Capa de riesgo: solo SUBE riesgo o fuerza clarificación. Inviolable.
- Contrato clasificador→capa→gate→ejecutores NO se toca.
- UI = OBSERVADOR del orquestador (7 estados: idle / capturando /
  procesando / gateado / clarificación / tarea en fondo / anuncio).
  Cero lógica de decisión en la UI. Sin estado "error": los fallos son
  mensajes/anuncios en el feed.
- Puente por eventos push Python→JS (prohibido polling). UI→Python
  solo 3 entradas: gate (Confirmar/Cancelar), clarificación, orden
  escrita.
- Gate por clic = MISMO punto de código que el "confirmo" hablado;
  primera respuesta gana.
- Canal de audio único; anuncios solo en IDLE; silencio/timeout = NO.
- Sandbox único: C:\Proyectos\hermano-ojo\sandbox\. El matching difuso
  solo mapea HACIA la lista blanca.
- Validación de audio: Gabriel confirma DE OÍDO; de UI: DE OJO.
- Un solo escritor en el repo (Claude Code). Codex descartado.

## Fase 4 — plan aprobado

3 sesiones:
1. Puente y esqueleto funcional sin estética + warm-up Ollama.
   EJECUTADA (fe69f4b) — corrección pendiente.
2. Estética y variantes de estado, vía especificación visual escrita
   (basada en pantallas 1a/1b/1d de Hermano_Ojov2.html: barra flotante
   compacta → panel expandido, estética macOS sobre Windows, copy
   es-MX, F8 real). El MVP es UNA ventana con 7 variantes de estado +
   feed + input. Fuera del MVP: historial navegable, settings desde
   UI, estadísticas, tray icon, wake word, toasts.
3. Convivencia UI+voz, resiliencia, empaquetar arranque cómodo (.bat o
   similar), docs y tag fase4-cierre.

Resultados de Sesión 1: calentar_motor() (primera orden ~102 s →
~13.6 s; ojo: tras >60 min sin uso vuelve la carga fría),
voz/notificador.py (pub-sub, primera-respuesta-gana), ejecutar_bucle()
compartido, módulo ui/, fix de race condition en router\log.py.
167 asserts, 8/8 suites verdes.

## Dónde vamos (punto exacto)

1. HECHO (19/07/2026, Cowork): corrección de Sesión 1. Nota: los
   síntomas reportados venían de restos de la sesión Codex descartada
   mezclados en el árbol local (que además estaba 4 commits atrás);
   ya se sincronizó y limpió. Lo único real que faltaba era el flag
   `--ui` (argparse) en voz\asistente.py. Adenda en FASE4_SESION1.md §10.
2. SIGUIENTE: smoke manual de 9 pasos (FASE4_SESION1.md §6) validado
   por Gabriel en vivo con `python voz\asistente.py --ui`. Meta: "9/9
   OK".
3. Después: redactar prompt de Sesión 2 (especificación visual).

## Preferencias de trabajo de Gabriel (SIEMPRE)

- Multi-paso: resumen del plan completo primero, luego UN paso por
  mensaje, esperando confirmación.
- Directo, sin relleno ni halagos. ESPAÑOL DE MÉXICO / latino neutro;
  nunca voseo argentino.
- Respuestas cortas y sin tecnicismos en lo operativo: comandos
  exactos para copiar y pegar + qué esperar en pantalla. Detalle
  técnico completo solo en prompts para Claude Code y análisis.
- Datos verificables; marcar [DATO NO VERIFICADO]; el código real es
  fuente de verdad sobre cualquier documento.
- Prompts para Claude Code: contexto, decisiones no-reabribles,
  entregables, validación con números reales, documentos+git, sección
  PROHIBIDO, y verificar APIs/SDKs contra lo instalado antes de
  escribir código.
- Git: árbol limpio antes de cada sesión; commits atómicos; tag solo
  al cierre de fase.
