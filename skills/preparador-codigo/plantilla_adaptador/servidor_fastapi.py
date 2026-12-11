"""Arranca una aplicación FastAPI (o cualquier ASGI) con los ajustes de prueba, con uvicorn, sin recarga y con un solo
proceso, en 127.0.0.1:<puerto>. Plantilla del preparador: cópiala a la carpeta de trabajo como servidor.py y pon
APP_ASGI (o la variable del mismo nombre en entorno.sh).

Uso (con las variables de entorno.sh):  venv/Scripts/python.exe servidor.py <puerto>
Lo arranca el adaptador: ARRANQUE = [python, servidor.py, "{puerto}"], CWD_ARRANQUE = la carpeta desde la que la
aplicación lee sus ficheros relativos (un .env «../.env», plantillas): la del código servido, no la del repositorio.

No se usa `fastapi dev`, `fastapi run` ni el `uvicorn --reload` del proyecto: la recarga abre un proceso hijo que en
Windows queda huérfano, y `fastapi run` puede levantar varios trabajadores. El ciclo de vida (lifespan) SÍ se ejecuta:
es lo que hace la aplicación al arrancar (crear tablas, abrir clientes) y lo que verán las pruebas con `with
TestClient(app)`.
"""
import os
import random
import sys
from pathlib import Path

if __name__ == "__main__" and any(x in ("-h", "--help") for x in sys.argv[1:]):
    print(__doc__)                   # antes de importar la app: --help no necesita el proyecto
    raise SystemExit(0)
sys.dont_write_bytecode = True       # nada de __pycache__ dentro del código servido
AQUI = Path(__file__).resolve().parent
#: La copia que se sirve (el adaptador la pasa en ADAPTADOR_RAIZ). Para un monorepo, la carpeta del backend.
RAIZ = Path(os.environ.get("ADAPTADOR_RAIZ") or AQUI / "repo").resolve()
#: "paquete.modulo:app" (objeto) o "paquete.modulo:crear_app()" (fábrica sin argumentos)
APP_ASGI = os.environ.get("APP_ASGI", "app.main:app")

sys.path.insert(0, str(AQUI / "guardia"))
sys.path.insert(0, str(AQUI))
sys.path.insert(2, str(RAIZ))

import guardia_red  # noqa: E402,F401  (ANTES que la app: ninguna conexión sale de 127.0.0.1)


def _crear():
    import importlib
    modulo, _, nombre = APP_ASGI.partition(":")
    fabrica = nombre.endswith("()")
    objeto = getattr(importlib.import_module(modulo), nombre.rstrip("()") or "app")
    return objeto() if fabrica else objeto


app = _crear()

if os.environ.get("SEMILLA_FIJA") == "1":
    # si alguna ruta elige al azar, dos respuestas del mismo código salen iguales (instantáneas HTTP)
    class _SemillaFija:
        def __init__(self, asgi):
            self.asgi = asgi

        async def __call__(self, scope, receive, send):
            if scope.get("type") == "http":
                random.seed(int(os.environ.get("SEMILLA_VALOR", "1")))
            await self.asgi(scope, receive, send)

    app = _SemillaFija(app)

if __name__ == "__main__":
    import uvicorn

    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 9002
    print(f"listo · http://127.0.0.1:{puerto} · {APP_ASGI} · raíz {RAIZ}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=puerto, reload=False, workers=1, lifespan="on", log_level="info",
                access_log=True)
