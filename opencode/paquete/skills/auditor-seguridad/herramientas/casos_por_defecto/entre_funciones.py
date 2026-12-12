# salta-ausencia: sin-cabeceras-de-seguridad
import requests
from flask import Flask, redirect, request
from werkzeug.utils import secure_filename

app = Flask(__name__)


def leer_fichero(nombre):
    with open("/srv/datos/" + nombre) as fh:  # salta: ruta-de-fichero-del-usuario (un salto)
        return fh.read()


def preparar(nombre):
    return componer(nombre)


def componer(nombre):
    return leer_otro(nombre)


def leer_otro(ruta):
    return open(ruta).read()  # salta: ruta-de-fichero-del-usuario (tres saltos)


def leer_seguro(nombre):
    return open("/srv/datos/" + secure_filename(nombre)).read()


def destino_pedido():
    return request.args.get("next", "/")


class Pasarela:
    def traer(self, url):
        return requests.get(url, timeout=5)  # salta: ssrf-con-url-del-usuario (método de una instancia)


pasarela = Pasarela()


@app.route("/a")
def a():
    return leer_fichero(request.args["f"])


@app.route("/b")
def b():
    return preparar(request.args["f"])


@app.route("/c")
def c():
    return leer_seguro(request.args["f"])


@app.route("/d")
def d():
    return redirect(destino_pedido())  # salta: redireccion-abierta (una función que devuelve la petición)


@app.route("/e")
def e():
    return pasarela.traer(request.args["url"]).text


@app.route("/f", methods=["POST"])
def f():
    serializador = MiSerializador(data=request.data)
    serializador.is_valid(raise_exception=True)
    return open(serializador.validated_data["ruta"]).read()  # salta: ruta-de-fichero-del-usuario (serializador)
