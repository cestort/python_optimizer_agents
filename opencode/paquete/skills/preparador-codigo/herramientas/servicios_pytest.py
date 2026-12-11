"""La comprobación de servicios DE VERDAD: un plugin de pytest que repite comprobar_servicios.py dentro de la sesión y
aborta (código 4) en cuanto algo no es de usar y tirar.

Por qué: comprobar_servicios.py, suelto, lee los ajustes antes de pytest. Pero el proyecto puede cambiarlos después: un
conftest al importarse, un gancho trylast o un envoltorio de pytest_collection_finish, un plugin en pytest_runtestloop,
una fixture de sesión o de función (también monkeypatch.setenv + ajustes recreados). Por eso se comprueba en:
  1. pytest_sessionstart (conftest de la raíz cargados);
  2. pytest_collection_finish (todos los conftest cargados);
  3. un envoltorio de pytest_runtestloop, antes del yield: después de TODOS los ganchos de la recogida y de los
     pytest_runtestloop tryfirst del proyecto, antes de la primera prueba;
  4. pytest_runtest_call (tryfirst): en CADA prueba, con sus fixtures ya montadas y antes de su cuerpo.
Lo caro (docker ps, netstat, el fichero hosts) se mide una vez en la sesión y queda en caché; releer los ajustes es
barato. En Flask, en cada prueba se miran además las apps que la prueba recibe como fixture (app.config).
Si no sale 0: pytest.exit(returncode=4) y el informe en SERVICIOS_PYTEST_SALIDA, con "aborto": true.

Uso (lo hacen linea_base.py y pruebas_proyecto.py --correr): con esta carpeta en PYTHONPATH,
  SERVICIOS_PYTEST='{"marco": "fastapi", "ajustes": "app.core.config:settings",
                     "desechable": ["127.0.0.1:5470=mi_proyecto_db"], "motor_produccion": "postgresql"}' \
  SERVICIOS_PYTEST_SALIDA=servicios_sesion.json  python -m pytest -p corte_red -p servicios_pytest ...
Sin SERVICIOS_PYTEST, aborta (4): no se corre nada sin comprobar.
SERVICIOS_PYTEST_POR_PRUEBA=0 apaga solo la comprobación de cada prueba (para medir cuánto cuesta; no lo uses).

Lo que NO ve:
  - lo que se conecta DENTRO de la propia fixture que cambia la URL, antes de que termine (la comprobación llega
    después). Para lo que va por el módulo socket, corte_red con CORTE_RED_PUERTOS_LOCALES lo corta igual; para
    libpq y mysqlclient (sockets en C), no;
  - lo que una prueba cambie en su propio cuerpo.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comprobar_servicios as cs  # noqa: E402

_HECHO = {}
_CACHE = {}
_POR_PRUEBA = {"veces": 0, "segundos": 0.0}


def _args():
    crudo = os.environ.get("SERVICIOS_PYTEST")
    if not crudo:
        return None
    d = json.loads(crudo)
    return argparse.Namespace(marco=d.get("marco"), ajustes=d.get("ajustes"), app=d.get("app"), config=d.get("config"),
                              entorno=None, desechable=d.get("desechable", []), no_desechable=d.get("no_desechable", []),
                              carpeta_desechable=d.get("carpeta_desechable", []),
                              motor_produccion=d.get("motor_produccion"))


def _maquina():
    if not _CACHE:
        _CACHE.update(cont=cs.contenedores(), oidos=cs.escuchando(), hosts=cs.mapa_hosts())
    return _CACHE


def _guardar():
    salida = os.environ.get("SERVICIOS_PYTEST_SALIDA")
    if salida:
        datos = dict(_HECHO, por_prueba={"comprobaciones": _POR_PRUEBA["veces"],
                                         "segundos_total": round(_POR_PRUEBA["segundos"], 3),
                                         "ms_por_prueba": round(1000 * _POR_PRUEBA["segundos"] / _POR_PRUEBA["veces"], 2)
                                         if _POR_PRUEBA["veces"] else None})
        Path(salida).write_text(cs.sin_secreto(json.dumps(datos, ensure_ascii=False, indent=1, default=str)),
                                encoding="utf-8")


def _abortar(momento, s):
    s["aborto"] = True
    _HECHO[momento] = s
    _guardar()
    motivo = "; ".join(s.get("hallazgos", []) + s.get("sin_leer", [])) or s.get("error", "")
    pytest.exit(cs.sin_secreto(f"servicios_pytest ({momento}): los servicios no son de usar y tirar "
                               f"(código {s['codigo']}): {motivo}"), returncode=4)


def _evaluar(a, cfg, origen, momento):
    m = _maquina()
    carpetas = [str(Path(c).resolve()) for c in a.carpeta_desechable]
    r = cs.evaluar(a.marco, cfg, a.desechable, carpetas, a.motor_produccion, m["cont"], m["oidos"], a.no_desechable,
                   m["hosts"])
    r.update(momento=momento, ajustes=origen)
    return r


def _comprobar(momento, item=None, completo=True):
    a = _args()
    if a is None:
        pytest.exit("servicios_pytest: falta SERVICIOS_PYTEST (marco, ajustes, desechables, motor): no se corre nada "
                    "sin comprobar los servicios", returncode=4)
    t0 = time.time()
    import warnings
    aviso = warnings.catch_warnings()        # leer ajustes obsoletos (Django) no debe sumar avisos a la suite
    aviso.__enter__()
    warnings.simplefilter("ignore")
    try:
        if a.marco == "flask" and a.app and item is not None:
            # por prueba, en Flask: la clase (si la hay) y las apps que la prueba recibe; no se crea otra app
            fuentes = []
            if a.config:
                modulo, _, clase = a.config.rpartition(".")
                obj = getattr(__import__(modulo, fromlist=[clase]), clase)
                fuentes.append(({k: getattr(obj, k) for k in dir(obj) if k.isupper()}, f"clase {a.config}"))
            for nombre, valor in (getattr(item, "funcargs", None) or {}).items():
                app = getattr(valor, "application", valor)          # un FlaskClient lleva su app en .application
                if hasattr(app, "url_map") and hasattr(app, "config"):
                    fuentes.append((dict(app.config), f"fixture {nombre}"))
            resultados = [_evaluar(a, cfg, origen, momento) for cfg, origen in fuentes]
            s = next((r for r in resultados if r["codigo"] != 0), resultados[0] if resultados else {"codigo": 0})
        else:
            cfg, origen = cs.cargar(a)
            s = _evaluar(a, cfg, origen, momento)
    except Exception as e:  # noqa: BLE001
        s = {"codigo": 4, "error": cs.sin_secreto(f"{type(e).__name__}: {e}"), "momento": momento}
    finally:
        aviso.__exit__(None, None, None)
    if item is not None:
        _POR_PRUEBA["veces"] += 1
        _POR_PRUEBA["segundos"] += time.time() - t0
    if s["codigo"] != 0:
        if item is not None:
            s["prueba"] = item.nodeid
        _abortar(momento, s)
    if completo:
        _HECHO[momento] = s
        _guardar()


def pytest_sessionstart(session):
    _comprobar("inicio de la sesión")


def pytest_collection_finish(session):
    _comprobar("tras recoger las pruebas")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtestloop(session):
    _comprobar("antes de la primera prueba (pytest_runtestloop)")
    yield


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item):
    if os.environ.get("SERVICIOS_PYTEST_POR_PRUEBA") == "0":
        return
    _comprobar("en cada prueba, con sus fixtures montadas", item=item, completo=False)


def pytest_sessionfinish(session):
    _guardar()
