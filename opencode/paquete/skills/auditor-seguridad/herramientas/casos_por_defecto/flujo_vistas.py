# salta-ausencia: sin-cabeceras-de-seguridad
import asyncio
import io
import os
import pickle
import subprocess
from pathlib import Path

import aiofiles
import jwt
import requests
import yaml
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from flask import Flask, render_template_string, request, send_from_directory
from markupsafe import Markup
from werkzeug.utils import secure_filename

app = Flask(__name__)
api = FastAPI()
BASE = Path("/srv/datos")
PERMITIDOS = {"api.ejemplo.invalid"}


@app.route("/leer")
def leer():
    nombre = request.args.get("f")
    with open(os.path.join("/srv/datos", nombre)) as fh:  # salta: ruta-de-fichero-del-usuario
        return fh.read()


@app.route("/leer2")
def leer2():
    datos = request.get_json()
    ruta = BASE / datos["fichero"]
    return ruta.read_text()  # salta: ruta-de-fichero-del-usuario


@api.get("/leer3/{nombre}")
async def leer3(nombre: str):
    async with aiofiles.open(f"/srv/datos/{nombre}") as fh:  # salta: ruta-de-fichero-del-usuario
        return await fh.read()


@api.get("/leer4/{nombre}")
def leer4(nombre: str):
    return io.open("/srv/" + nombre).read()  # salta: ruta-de-fichero-del-usuario


@api.get("/leer-bien/{nombre}")
def leer_bien(nombre: str):
    ruta = (BASE / nombre).resolve()
    if not ruta.is_relative_to(BASE):
        return None
    return FileResponse(ruta)


@app.route("/leer-bien2")
def leer_bien2():
    return open(os.path.join("/srv", secure_filename(request.args["f"]))).read()


@app.route("/leer-bien3/<nombre>")
def leer_bien3(nombre):
    return send_from_directory("/srv", nombre)


@app.route("/ping")
def ping():
    host = request.args["h"]
    return os.popen("ping -c 1 " + host).read()  # salta: orden-de-shell (modulo os)


@app.route("/ping2")
def ping2():
    destino = request.form.get("d")
    return subprocess.check_output(f"nslookup {destino}", shell=True)  # salta: orden-de-shell (modulo subprocess)


async def comprimir(carpeta):
    await asyncio.create_subprocess_shell("tar czf copia.tgz " + carpeta)  # salta: orden-de-shell (modulo asyncio)


@app.route("/ping-bien")
def ping_bien():
    return subprocess.check_output(["ping", "-c", "1", request.args["h"]])


def limpiar():
    os.system("rm -rf /tmp/cache-fija")


def ir(request):
    destino = request.GET.get("next", "/")
    return redirect(destino)  # salta: redireccion-abierta


def ir_bien(request):
    destino = request.GET.get("next", "/")
    if not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        destino = "/"
    return redirect(destino)


@app.route("/traer")
def traer():
    return requests.get(request.args["url"], timeout=5).text  # salta: ssrf-con-url-del-usuario (modulo requests)


@app.route("/traer-bien")
def traer_bien():
    url = request.args["url"]
    if url not in PERMITIDOS:
        return "no"
    return requests.get(url, timeout=5).text


@app.route("/buscar")
def buscar():
    q = request.args.get("q", "")
    consulta = "SELECT * FROM t WHERE n = '%s'" % q
    return str(db.cursor().execute(consulta).fetchall())  # salta: sql-con-datos-del-usuario


@app.route("/buscar-bien")
def buscar_bien():
    return str(db.cursor().execute("SELECT * FROM t WHERE n = ?", (request.args.get("q"),)).fetchall())


@app.route("/calc")
def calc():
    return str(eval(request.args["expr"]))  # salta: eval-con-datos-del-usuario (modulo builtins)


@app.route("/saludo")
def saludo():
    plantilla = "<h1>Hola " + request.args.get("nombre", "") + "</h1>"
    return render_template_string(plantilla)  # salta: plantilla-con-datos-del-usuario (modulo flask)


@app.route("/cargar", methods=["POST"])
def cargar():
    return str(pickle.loads(request.data))  # salta: deserializacion-de-datos-del-usuario (modulo pickle)


@app.route("/cargar-yaml", methods=["POST"])
def cargar_yaml():
    return str(yaml.load(request.data, Loader=yaml.SafeLoader))


@app.route("/eco")
def eco():
    return Markup("<p>" + request.args.get("t", "") + "</p>")  # salta: html-sin-escapar-con-datos-del-usuario (modulo markupsafe)


@api.get("/eco2")
def eco2(texto: str):
    return HTMLResponse(f"<p>{texto}</p>")  # salta: html-sin-escapar-con-datos-del-usuario


def verificar_token(token, clave):
    cabecera = jwt.get_unverified_header(token)
    return jwt.decode(token, clave, algorithms=[cabecera["alg"]])  # salta: jwt-algoritmo-de-la-entrada (modulo jwt)


def verificar_token_bien(token, clave):
    return jwt.decode(token, clave, algorithms=["HS256"])


@api.get("/perfil")
def perfil(usuario=Depends(usuario_actual)):
    return open(usuario.foto).read()
