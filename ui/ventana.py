"""Ventana pywebview (Fase 4 · Sesión 1) — puente mínimo, SIN estética (S2).

Verificado contra lo instalado antes de escribir esto (no se asumió de
memoria): pywebview 6.2.1, backend `edgechromium` (WebView2 Runtime presente
en el equipo). `Window.evaluate_js()` se probó en vivo como seguro de llamar
desde un hilo de fondo con este backend (5 llamadas concurrentes desde un
hilo distinto al principal, sin excepción, valor final correcto).

Decisiones del brief aplicadas:
  - La UI es un OBSERVADOR de `notificador` — cero lógica de decisión aquí.
  - Push por EVENTOS (`notificar` -> `evaluate_js`); CERO polling.
  - Si la ventana se cierra, el bucle de voz SIGUE vivo (hilo aparte); solo
    se pierde el observador, no el asistente.

Límite conocido de esta sesión (documentado, no resuelto): con la ventana
abierta, `webview.start()` ocupa el hilo principal con el message-loop nativo
de WebView2; un Ctrl+C en la consola mientras la ventana sigue abierta no
dispara el cierre limpio de `ejecutar_bucle` (que corre en OTRO hilo y no
recibe la señal). Cerrar la ventana primero deja el bucle de voz corriendo en
consola con Ctrl+C funcionando normal ahí. Pulido de cierre en modo ventana
queda para la Sesión 2/3.
"""
import json
import threading
from pathlib import Path

import webview

from notificador import suscribir, desuscribir
from puente import PuenteUI

HTML = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")


def arrancar_con_ventana(voz, stt, captura, fondo, clasificar_fn, cfg):
    """Crea la ventana, suscribe el reenvío de eventos y arranca el bucle de
    voz (compartido con la consola) en un hilo aparte."""
    from asistente import ejecutar_bucle   # import diferido: evita ciclo de import

    puente = PuenteUI(voz, clasificar_fn, fondo)
    ventana = webview.create_window(
        "Hermano Ojo", html=HTML, js_api=puente,
        width=cfg.get("ui_width", 520), height=cfg.get("ui_height", 640))

    def reenviar(evento):
        # Notificar puede venir de CUALQUIER hilo (voz, fondo, clic de la UI).
        # Un fallo aquí (p. ej. ventana ya destruida) se ignora: la voz sigue.
        try:
            ventana.evaluate_js(
                f"window._recibirEvento({json.dumps(evento, ensure_ascii=False)})")
        except Exception:
            pass

    cb = suscribir(reenviar)

    def al_arrancar():
        try:
            ejecutar_bucle(voz, stt, captura, fondo, clasificar_fn, cfg)
        finally:
            desuscribir(cb)

    hilo_voz = threading.Thread(target=al_arrancar, name="bucle-voz", daemon=True)
    webview.start(hilo_voz.start, gui="edgechromium")
    # webview.start() retorna cuando la ventana se cierra; el bucle de voz
    # (hilo daemon) sigue vivo. Lo esperamos aquí para que el proceso no
    # termine (y mate el daemon) apenas se cierra la ventana.
    print("\n[ui] la ventana se cerró; la voz SIGUE activa. Ctrl+C en esta "
          "consola para salir del asistente.")
    try:
        hilo_voz.join()
    except KeyboardInterrupt:
        print("\n[ui] Ctrl+C recibido con la ventana ya cerrada — saliendo "
              "(el cierre limpio de una tarea en fondo puede no completarse "
              "en este camino; ver limitación documentada en este módulo).")
