import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from flask import Flask, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)
CARPETA = "/srv/descargas"


@app.route("/descargar")
def descargar():
    nombre = request.args.get("nombre")
    # ruleid: ruta-de-fichero-del-usuario
    return send_file(os.path.join(CARPETA, nombre))


@app.route("/fichero/<path:nombre>")
def fichero(nombre):
    # ruleid: ruta-de-fichero-del-usuario
    return send_file(CARPETA + "/" + nombre)


@app.route("/bien/<nombre>")
def bien(nombre):
    # ok: ruta-de-fichero-del-usuario
    return send_from_directory(CARPETA, nombre)


@app.route("/bien2")
def bien2():
    nombre = secure_filename(request.args.get("nombre", ""))
    # ok: ruta-de-fichero-del-usuario
    return send_file(os.path.join(CARPETA, nombre))


@app.route("/fijo")
def fijo():
    # ok: ruta-de-fichero-del-usuario
    return send_file(os.path.join(CARPETA, "manual.pdf"))


api = FastAPI()
BASE = Path("/srv/descargas")


@api.get("/f/{nombre}")
def f_mal(nombre: str):
    # ruleid: ruta-de-fichero-del-usuario
    return FileResponse(BASE / nombre)


@api.get("/f2/{nombre}")
def f_bien(nombre: str):
    ruta = (BASE / nombre).resolve()
    if not ruta.is_relative_to(BASE):
        raise HTTPException(status_code=404)
    # ok: ruta-de-fichero-del-usuario
    return FileResponse(ruta)


@app.route("/comun")
def comun():
    ruta = os.path.realpath(os.path.join(CARPETA, request.args.get("f", "")))
    if os.path.commonpath([CARPETA, ruta]) != CARPETA:
        abort(404)
    # ok: ruta-de-fichero-del-usuario
    return send_file(ruta)


@app.route("/base")
def base():
    # ok: ruta-de-fichero-del-usuario
    return send_file(os.path.join(CARPETA, os.path.basename(request.args.get("f", ""))))


@app.route("/leer")
def leer():
    nombre = request.args.get("f")
    # ruleid: ruta-de-fichero-del-usuario
    with open(os.path.join(CARPETA, nombre)) as fh:
        return fh.read()


@app.route("/leer2")
def leer2():
    datos = request.get_json()
    ruta = BASE / datos["fichero"]
    # ruleid: ruta-de-fichero-del-usuario
    return ruta.read_text()


@api.get("/borrar/{nombre}")
def borrar(nombre: str):
    # ruleid: ruta-de-fichero-del-usuario
    os.remove(f"/srv/subidas/{nombre}")


@app.route("/leer-bien")
def leer_bien():
    # ok: ruta-de-fichero-del-usuario
    return open(os.path.join(CARPETA, secure_filename(request.args["f"]))).read()
