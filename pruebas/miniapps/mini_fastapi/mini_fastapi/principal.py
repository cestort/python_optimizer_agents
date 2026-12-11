"""Mini aplicación FastAPI del banco de la red de pruebas: rutas JSON y HTML con SQLite (sqlite3 de serie).

La base se inyecta con la dependencia `obtener_db`; las pruebas la cambian con `app.dependency_overrides`.
"""
from __future__ import annotations

import os
import sqlite3
from typing import Iterator

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import azar, calculos

app = FastAPI(title="mini_fastapi")


def obtener_db() -> Iterator[sqlite3.Connection]:
    conexion = sqlite3.connect(os.environ.get("MINI_FASTAPI_BASE", ":memory:"), check_same_thread=False)
    conexion.row_factory = sqlite3.Row
    preparar_tabla(conexion)
    try:
        yield conexion
        conexion.commit()
    finally:
        conexion.close()


def preparar_tabla(conexion: sqlite3.Connection) -> None:
    conexion.execute(
        "CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, creado TEXT, cliente TEXT, total REAL)"
    )


class PedidoEntrada(BaseModel):
    cliente: str
    importe: float
    descuento: int = 0


@app.get("/salud")
def salud():
    return {"ok": True, "hora": azar.sello()}


@app.get("/precio")
def precio(precio: float, descuento: int = 0):
    try:
        return {"precio_final": calculos.precio_final(precio, descuento)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/edad/{edad}")
def edad(edad: int):
    return {"categoria": calculos.categoria_edad(edad)}


@app.get("/pedidos")
def lista_pedidos(db: sqlite3.Connection = Depends(obtener_db)):
    filas = db.execute("SELECT id, creado, cliente, total FROM pedidos ORDER BY creado, id").fetchall()
    return {"pedidos": [dict(f) for f in filas]}


@app.post("/pedidos", status_code=201)
async def crear_pedido(entrada: PedidoEntrada, db: sqlite3.Connection = Depends(obtener_db)):
    total = calculos.precio_final(entrada.importe, entrada.descuento)
    t = azar.ticket(total)
    db.execute(
        "INSERT INTO pedidos (id, creado, cliente, total) VALUES (?, ?, ?, ?)",
        (t["id"], t["creado"], entrada.cliente, total),
    )
    return t


@app.get("/sorteo")
def sorteo(n: int = 5):
    return {"numeros": azar.sorteo(n)}


@app.get("/pagina", response_class=HTMLResponse)
def pagina():
    return (
        f"<html><body><h1>Tienda</h1><p>Generada el {azar.sello()}</p>"
        f"<p>Referencia {azar.nuevo_id()}</p></body></html>"
    )
