from flask import Flask, request
from sqlalchemy import text

app = Flask(__name__)


@app.route("/buscar")
def buscar():
    q = request.args.get("q", "")
    consulta = "SELECT * FROM t WHERE n = '%s'" % q
    # ruleid: sql-con-datos-del-usuario
    return str(db.cursor().execute(consulta).fetchall())


@app.route("/buscar2")
def buscar2():
    # ruleid: sql-con-datos-del-usuario
    return str(sesion.execute(text(f"SELECT * FROM t WHERE n = '{request.args['q']}'")).all())


@app.route("/buscar-bien")
def buscar_bien():
    # ok: sql-con-datos-del-usuario
    return str(db.cursor().execute("SELECT * FROM t WHERE n = ?", (request.args.get("q"),)).fetchall())


@app.route("/por-id")
def por_id():
    # ok: sql-con-datos-del-usuario
    return str(db.cursor().execute("SELECT * FROM t WHERE id = %d" % int(request.args["id"])).fetchall())
