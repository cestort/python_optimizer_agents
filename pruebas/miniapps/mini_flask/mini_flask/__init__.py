"""Mini aplicación Flask del banco de la red de pruebas: rutas JSON y HTML con SQLite (sqlite3 de serie)."""
from __future__ import annotations

import sqlite3

from flask import Flask, g, jsonify, request

from . import azar, calculos


def _db():
    if "db" not in g:
        g.db = sqlite3.connect(g.app_config["BASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute(
            "CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, creado TEXT, cliente TEXT, total REAL)"
        )
    return g.db


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(BASE=":memory:", TESTING=False)
    if config:
        app.config.update(config)

    @app.before_request
    def _antes():
        g.app_config = app.config

    @app.teardown_appcontext
    def _cerrar(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.commit()
            db.close()

    @app.get("/salud")
    def salud():
        return jsonify(ok=True, hora=azar.sello())

    @app.get("/precio")
    def precio():
        try:
            valor = calculos.precio_final(float(request.args["precio"]), int(request.args.get("descuento", 0)))
        except (KeyError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(precio_final=valor)

    @app.get("/edad/<int:edad>")
    def edad(edad):
        return jsonify(categoria=calculos.categoria_edad(edad))

    @app.get("/pedidos")
    def lista_pedidos():
        filas = _db().execute("SELECT id, creado, cliente, total FROM pedidos ORDER BY creado, id").fetchall()
        return jsonify(pedidos=[dict(f) for f in filas])

    @app.post("/pedidos")
    def crear_pedido():
        datos = request.get_json(force=True)
        total = calculos.precio_final(float(datos["importe"]), int(datos.get("descuento", 0)))
        t = azar.ticket(total)
        _db().execute(
            "INSERT INTO pedidos (id, creado, cliente, total) VALUES (?, ?, ?, ?)",
            (t["id"], t["creado"], datos["cliente"], total),
        )
        return jsonify(t), 201

    @app.get("/sorteo")
    def sorteo():
        return jsonify(numeros=azar.sorteo(int(request.args.get("n", 5))))

    @app.get("/pagina")
    def pagina():
        return (
            f"<html><body><h1>Tienda</h1><p>Generada el {azar.sello()}</p>"
            f"<p>Referencia {azar.nuevo_id()}</p></body></html>"
        )

    return app
