"""contar_consultas: plugin de pytest que cuenta las sentencias SQL que ejecuta cada prueba en su fase «call».

Sirve para comprobar que oro_plugin NO cambia lo que graba: red.py pasa las pruebas con este plugin sin el oro y
con el oro, y compara el número de sentencias de cada prueba que llama a una función observada. Si cambia, el
plugin hizo consultas (o abrió transacciones) que el código probado no hacía: el oro no vale (salida 3 en red.py).

Cuenta en los tres caminos que también mira oro_plugin: SQLAlchemy (evento before_cursor_execute de Engine),
Django (CursorWrapper.execute/executemany) y sqlite3 de serie (traza de la conexión, compartida con oro_plugin en
_trazas_sqlite). Solo la fase «call» (no fixtures: la creación de la base de pruebas va en «setup»).

Uso:
    python -m pytest -p contar_consultas --consultas-informe=FICHERO.json ...
    python contar_consultas.py --autoprueba | --help

Códigos de la herramienta: 0 autoprueba bien; 1 mal; 2 uso. Como plugin no cambia el código de pytest.
"""
from __future__ import annotations

import json
import os
import sys
import threading

VERSION = "1.0.0"
_CLAVE = "_contar_consultas"


class Contador:
    def __init__(self):
        self.activo = False
        self.n = 0
        self.por_prueba: dict = {}
        self.detalle: list = []
        self.detalle_por_prueba: dict = {}
        self.cerrojo = threading.Lock()
        self._deshacer = []

    def contar(self, sentencia=None):
        if self.activo:
            with self.cerrojo:
                self.n += 1
                if os.environ.get("CONTAR_CONSULTAS_DETALLE"):
                    self.detalle.append(f"{threading.current_thread().name}: {str(sentencia)[:120]}")

    def instalar(self):
        try:
            from sqlalchemy import event
            from sqlalchemy.engine import Engine

            def antes(conn, cursor, statement, parameters, context, executemany):
                self.contar(statement)

            event.listen(Engine, "before_cursor_execute", antes)
            self._deshacer.append(lambda: event.remove(Engine, "before_cursor_execute", antes))
        except Exception:  # noqa: BLE001
            pass
        try:
            if "django" in sys.modules:
                from django.db.backends import utils as du

                ex, many = du.CursorWrapper.execute, du.CursorWrapper.executemany
                contador = self

                def execute(cur, sql, params=None):
                    contador.contar(sql)
                    return ex(cur, sql, params)

                def executemany(cur, sql, param_list):
                    contador.contar(sql)
                    return many(cur, sql, param_list)

                du.CursorWrapper.execute, du.CursorWrapper.executemany = execute, executemany

                def deshacer():
                    du.CursorWrapper.execute, du.CursorWrapper.executemany = ex, many

                self._deshacer.append(deshacer)
        except Exception:  # noqa: BLE001
            pass
        try:
            import _trazas_sqlite

            def traza(_id, sentencia):
                self.contar(sentencia)

            _trazas_sqlite.suscribir(traza)
            self._deshacer.append(lambda: _trazas_sqlite.desuscribir(traza))
        except Exception:  # noqa: BLE001
            pass

    def desinstalar(self):
        for f in reversed(self._deshacer):
            try:
                f()
            except Exception:  # noqa: BLE001
                pass


def pytest_addoption(parser):
    parser.getgroup("contar_consultas").addoption(
        "--consultas-informe", dest="consultas_informe", default=None, help="JSON {nodeid: sentencias en «call»}")


def pytest_configure(config):
    if not config.getoption("consultas_informe"):
        return
    c = Contador()
    setattr(config, _CLAVE, c)


def pytest_collection_finish(session):
    # después de importar los módulos de pruebas (Django ya está montado) y ANTES que oro_plugin, que también
    # se instala aquí: el orden da igual porque las trazas de sqlite3 son compartidas
    c = getattr(session.config, _CLAVE, None)
    if c is not None:
        c.instalar()


try:
    import pytest as _pytest

    @_pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(item):
        c = getattr(item.config, _CLAVE, None)
        if c is None:
            yield
            return
        c.n = 0
        c.detalle = []
        c.activo = True
        try:
            yield
        finally:
            c.activo = False
            c.por_prueba[item.nodeid] = c.n
            if c.detalle:
                c.detalle_por_prueba[item.nodeid] = c.detalle
except ImportError:
    pass


def pytest_unconfigure(config):
    c = getattr(config, _CLAVE, None)
    if c is None:
        return
    c.desinstalar()
    ruta = config.getoption("consultas_informe")
    os.makedirs(os.path.dirname(os.path.abspath(ruta)), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(c.por_prueba, f, ensure_ascii=False, indent=1, sort_keys=True)
    if c.detalle_por_prueba:
        with open(ruta + ".detalle.json", "w", encoding="utf-8") as f:
            json.dump(c.detalle_por_prueba, f, ensure_ascii=False, indent=1, sort_keys=True)


def autoprueba() -> int:
    import subprocess
    import tempfile

    fallos = []
    aqui = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "test_c.py"), "w", encoding="utf-8") as f:
            f.write("import sqlite3\n\ndef test_dos():\n    c = sqlite3.connect(':memory:')\n"
                    "    c.execute('select 1')\n    c.execute('select 2')\n\ndef test_cero():\n    assert 1\n")
        salida = os.path.join(d, "c.json")
        entorno = dict(os.environ, PYTHONPATH=aqui, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                            "-p", "contar_consultas", "--consultas-informe=" + salida, "test_c.py"], cwd=d,
                           env=entorno, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            fallos.append(f"pytest salió {r.returncode}: {r.stdout[-800:]}")
        else:
            datos = json.load(open(salida, encoding="utf-8"))
            if datos.get("test_c.py::test_dos") != 2 or datos.get("test_c.py::test_cero") != 0:
                fallos.append(f"recuento inesperado: {datos}")
        # con oro_plugin a la vez, el recuento no cambia (trazas de sqlite3 compartidas)
        salida2 = os.path.join(d, "c2.json")
        with open(os.path.join(d, "m_c.py"), "w", encoding="utf-8") as f:
            f.write("def f(c):\n    return c.execute('select 3').fetchone()[0]\n")
        with open(os.path.join(d, "test_c2.py"), "w", encoding="utf-8") as f:
            f.write("import sqlite3\nfrom m_c import f\n\ndef test_f():\n    c = sqlite3.connect(':memory:')\n"
                    "    assert f(c) == 3\n")
        entorno["PYTHONPATH"] = os.pathsep.join([aqui, d])
        r2 = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                             "-p", "contar_consultas", "--consultas-informe=" + salida2, "-p", "oro_plugin",
                             "--oro-grabar=" + os.path.join(d, "o"), "--oro-observar=m_c:f", "test_c2.py"], cwd=d,
                            env=entorno, capture_output=True, text=True, timeout=300)
        if r2.returncode != 0 or json.load(open(salida2, encoding="utf-8")).get("test_c2.py::test_f") != 1:
            fallos.append(f"con oro_plugin: salida {r2.returncode}, recuento {open(salida2).read() if os.path.exists(salida2) else '-'}")
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de contar_consultas: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--autoprueba":
        return autoprueba()
    print("uso: contar_consultas.py --autoprueba | --help   (como plugin: pytest -p contar_consultas)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
