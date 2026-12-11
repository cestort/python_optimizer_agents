"""Siembra fija para las instantáneas: tres pedidos con identificadores y fechas fijos.

`base_temporal()` da una base SQLite de usar y tirar dentro de INSTANTANEAS_TMP (la pone instantaneas.py).
"""
import os
import sqlite3
import tempfile

PEDIDOS = [
    ("00000000-0000-4000-8000-000000000001", "2026-06-01T10:00:00+00:00", "ana", 90.0),
    ("00000000-0000-4000-8000-000000000002", "2026-06-02T11:30:00+00:00", "luis", 45.5),
    ("00000000-0000-4000-8000-000000000003", "2026-06-03T09:15:00+00:00", "marta", 12.0),
]


def base_temporal() -> str:
    carpeta = os.environ.get("INSTANTANEAS_TMP") or tempfile.mkdtemp(prefix="mini_flask_")
    return os.path.join(carpeta, "tienda.db")


def sembrar(app) -> None:
    ruta = base_temporal()
    app.config["BASE"] = ruta
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, creado TEXT, cliente TEXT, total REAL)")
    con.executemany("INSERT INTO pedidos VALUES (?, ?, ?, ?)", PEDIDOS)
    con.commit()
    con.close()
