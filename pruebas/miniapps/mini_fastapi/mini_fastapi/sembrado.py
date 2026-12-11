"""Siembra fija para las instantáneas: base SQLite de usar y tirar (en INSTANTANEAS_TMP) con tres pedidos,
inyectada con `app.dependency_overrides`."""
import os
import sqlite3
import tempfile

from .principal import obtener_db, preparar_tabla

PEDIDOS = [
    ("00000000-0000-4000-8000-000000000001", "2026-06-01T10:00:00+00:00", "ana", 90.0),
    ("00000000-0000-4000-8000-000000000002", "2026-06-02T11:30:00+00:00", "luis", 45.5),
    ("00000000-0000-4000-8000-000000000003", "2026-06-03T09:15:00+00:00", "marta", 12.0),
]


def sembrar(app) -> None:
    carpeta = os.environ.get("INSTANTANEAS_TMP") or tempfile.mkdtemp(prefix="mini_fastapi_")
    ruta = os.path.join(carpeta, "tienda.db")
    con = sqlite3.connect(ruta)
    preparar_tabla(con)
    con.executemany("INSERT INTO pedidos VALUES (?, ?, ?, ?)", PEDIDOS)
    con.commit()
    con.close()

    def db_prueba():
        conexion = sqlite3.connect(ruta, check_same_thread=False)
        conexion.row_factory = sqlite3.Row
        try:
            yield conexion
            conexion.commit()
        finally:
            conexion.close()

    app.dependency_overrides[obtener_db] = db_prueba
