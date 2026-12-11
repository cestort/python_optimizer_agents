"""Arranca la aplicación Flask con los ajustes de prueba, sin recarga ni gevent, en 127.0.0.1:<puerto>.
Plantilla del preparador: cópiala a la carpeta de trabajo como servidor.py y rellena FABRICA y CONFIG.

Uso (con las variables de entorno.sh):  venv/Scripts/python.exe servidor.py <puerto>
Lo arranca el adaptador (ARRANQUE = [python, servidor.py, "{puerto}"], CWD_ARRANQUE = carpeta de trabajo).
También lo importan rutas_flask.py y modelos_flask.py («servidor:app»): por eso la app se crea al importar.

No se usa el serve.py / wsgi.py / `flask run` del proyecto: suelen parchear gevent, arrancar en depuración con
recarga (un proceso hijo que queda huérfano) o fijar la configuración de producción.
"""
import os
import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True       # nada de __pycache__ dentro del repositorio, aunque se lance sin entorno.sh
AQUI = Path(__file__).resolve().parent
#: La copia del repositorio que se sirve (el adaptador la pasa en ADAPTADOR_RAIZ y en <PREFIJO>_RAIZ).
RAIZ = Path(os.environ.get("ADAPTADOR_RAIZ") or AQUI / "repo").resolve()
#: Cómo se crea la app: "paquete:create_app" (fábrica), "paquete.modulo:app" (objeto) o "fichero.py:app".
FABRICA = os.environ.get("APP_FABRICA", "paquete:create_app")
#: Argumento de la fábrica (la clase de ajustes de prueba, en ajustes/), o "" si no lleva.
CONFIG = os.environ.get("APP_CONFIG", "ajustes_prueba.ConfigPrueba")

sys.path.insert(0, str(AQUI / "ajustes"))
sys.path.insert(0, str(AQUI))
sys.path.insert(2, str(RAIZ))

import guardia_red  # noqa: E402,F401  (ANTES que la app: ninguna conexión sale de 127.0.0.1)


def _crear():
    import importlib
    modulo, _, nombre = FABRICA.partition(":")
    if modulo.endswith(".py"):
        sys.path.insert(0, str(Path(modulo).resolve().parent))
        modulo = Path(modulo).stem
    objeto = getattr(importlib.import_module(modulo), nombre or "app")
    if hasattr(objeto, "url_map"):
        return objeto
    return objeto(CONFIG) if CONFIG else objeto()


app = _crear()

# Plantillas en caché: sin depuración, Flask no relee las plantillas cambiadas y la estilista o el corrector no ven
# sus cambios hasta reiniciar (y un reinicio cierra las sesiones guardadas en el servidor). Se fuerza la recarga.
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True

if os.environ.get("SEMILLA_FIJA") == "1":
    # si alguna vista elige al azar, dos capturas del mismo código salen iguales
    @app.before_request
    def _semilla_fija():
        random.seed(int(os.environ.get("SEMILLA_VALOR", "1")))

if __name__ == "__main__":
    from werkzeug.serving import make_server

    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    servidor = make_server("127.0.0.1", puerto, app, threaded=True)
    print(f"listo · http://127.0.0.1:{puerto} · {FABRICA}{f'({CONFIG})' if CONFIG else ''} · raíz {RAIZ}", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
