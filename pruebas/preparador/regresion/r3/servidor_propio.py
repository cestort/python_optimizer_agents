"""N10: con CORTE_RED_PUERTOS_LOCALES=ninguno, un servidor de pruebas DEL PROPIO PROCESO tiene que seguir funcionando:
  1. http.server en un hilo (lo mismo que hace live_server de Django: socketserver, bind + listen en Python);
  2. uvicorn en un hilo (asyncio create_server) con una app FastAPI, pedido con httpx;
  3. TestClient de FastAPI (sin sockets).
Y al cerrar el servidor, su puerto vuelve a quedar cortado. Sale con 0 si todo es así.
Se lanza con: PYTHONPATH=<herramientas> CORTE_RED_PUERTOS_LOCALES=ninguno python servidor_propio.py
"""
import http.server
import socket
import sys
import threading
import time
import urllib.request

import corte_red  # noqa: F401  (pone el corte)

fallos = []


def pedir(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status


# 1. http.server en un hilo
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
puerto = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    print("1. http.server propio:", pedir(f"http://127.0.0.1:{puerto}/"))
except OSError as e:
    fallos.append(f"http.server propio cortado: {e}")
srv.shutdown()
srv.server_close()
try:
    socket.create_connection(("127.0.0.1", puerto), timeout=2).close()
    fallos.append("tras cerrar el servidor propio, su puerto sigue abierto")
except OSError as e:
    print("   tras cerrarlo:", "cortado" if "corte_red" in str(e) else f"otro error ({e})")
    if "corte_red" not in str(e):
        fallos.append(f"tras cerrarlo no lo corta corte_red: {e}")

# 2. uvicorn en un hilo
try:
    import httpx
    import uvicorn
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/salud")
    def salud():
        return {"ok": True}

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p2 = s.getsockname()[1]
    s.close()
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=p2, log_level="error"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    for _ in range(50):
        if servidor.started:
            break
        time.sleep(0.1)
    try:
        print("2. uvicorn propio:", httpx.get(f"http://127.0.0.1:{p2}/salud", timeout=5).json())
    except Exception as e:  # noqa: BLE001
        fallos.append(f"uvicorn propio cortado: {e}")
    servidor.should_exit = True
    hilo.join(5)

    # 3. TestClient
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        print("3. TestClient:", c.get("/salud").json())
except ImportError as e:
    print("sin uvicorn/fastapi/httpx:", e)

print("BIEN" if not fallos else "FALLA: " + "; ".join(fallos))
sys.exit(0 if not fallos else 1)
