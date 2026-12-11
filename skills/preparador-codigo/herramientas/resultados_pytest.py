"""Plugin de pytest que apunta el resultado de cada prueba por su nodeid (el que se puede volver a pasar a pytest) y
los ficheros que no se pudieron recoger. Lo carga linea_base.py (-p resultados_pytest) con RESULTADOS_PYTEST=<fichero>.

Una línea JSON por evento: {"nodeid": …, "fase": "setup|call|teardown", "resultado": "passed|failed|skipped"} y, por
cada fichero que no se pudo recoger, {"recogida": "<ruta>", "resultado": "error", "motivo": …}. linea_base.py los
reduce a un resultado por prueba (el peor de sus fases: error en setup/teardown, failed en call, skipped, passed).
"""
import json
import os

_FICHERO = os.environ.get("RESULTADOS_PYTEST")


def _escribir(fila):
    if not _FICHERO:
        return
    with open(_FICHERO, "a", encoding="utf-8") as f:
        f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def pytest_runtest_logreport(report):
    resultado = report.outcome
    if getattr(report, "wasxfail", None):
        resultado = "skipped"                            # xfail y xpass no cambian de un orden a otro: aparte
    _escribir({"nodeid": report.nodeid, "fase": report.when, "resultado": resultado})


def pytest_collectreport(report):
    if report.failed:
        _escribir({"recogida": report.nodeid or "?", "resultado": "error",
                   "motivo": str(report.longrepr).strip().splitlines()[-1][:300] if report.longrepr else ""})
