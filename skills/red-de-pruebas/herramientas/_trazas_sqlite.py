"""Un solo enganche a `sqlite3.connect` para varias herramientas (oro_plugin y contar_consultas).

`sqlite3.Connection.set_trace_callback` admite UNA sola función: si cada herramienta pusiera la suya, la segunda
taparía a la primera (y el recuento de consultas cambiaría al poner el plugin). Aquí se envuelve `sqlite3.connect`
una vez; cada conexión nueva recibe una traza que avisa a todos los suscriptores con (id de la conexión, sentencia).
"""
from __future__ import annotations

import sqlite3
import threading

_SUSCRIPTORES: list = []
PROPIAS = {"coverage", "pytest_cov", "_hypothesis_pytestplugin", "hypothesis", "cosmic_ray"}
_ESTADO = {"original": None, "usos": 0}
_CERROJO = threading.Lock()


def suscribir(funcion) -> None:
    """funcion(id_conexion, sentencia). Instala el enganche la primera vez."""
    with _CERROJO:
        _SUSCRIPTORES.append(funcion)
        _ESTADO["usos"] += 1
        if _ESTADO["original"] is None:
            original = sqlite3.connect
            _ESTADO["original"] = original

            def connect(*a, **k):
                con = original(*a, **k)
                # las bases de las propias herramientas de medida (coverage guarda sus datos en sqlite3) no son del
                # proyecto: no se trazan (si no, el recuento cambiaría con --cov y saldrían en efectos_bd)
                import sys as _sys

                llamador = _sys._getframe(1).f_globals.get("__name__", "")
                if llamador.split(".")[0] in PROPIAS:
                    return con
                clave = id(con)

                def traza(sentencia):
                    for f in list(_SUSCRIPTORES):
                        try:
                            f(clave, sentencia)
                        except Exception:  # noqa: BLE001 (una traza nunca rompe la consulta)
                            pass

                try:
                    con.set_trace_callback(traza)
                except Exception:  # noqa: BLE001
                    pass
                return con

            sqlite3.connect = connect


def desuscribir(funcion) -> None:
    with _CERROJO:
        if funcion in _SUSCRIPTORES:
            _SUSCRIPTORES.remove(funcion)
        _ESTADO["usos"] = max(0, _ESTADO["usos"] - 1)
        if _ESTADO["usos"] == 0 and _ESTADO["original"] is not None:
            sqlite3.connect = _ESTADO["original"]
            _ESTADO["original"] = None
