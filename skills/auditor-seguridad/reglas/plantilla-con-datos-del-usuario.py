from flask import Flask, render_template, render_template_string, request
from jinja2 import Environment

app = Flask(__name__)
entorno = Environment()


@app.route("/saludo")
def saludo():
    plantilla = "<h1>Hola " + request.args.get("nombre", "") + "</h1>"
    # ruleid: plantilla-con-datos-del-usuario
    return render_template_string(plantilla)


@app.route("/saludo2")
def saludo2():
    # ruleid: plantilla-con-datos-del-usuario
    return entorno.from_string(request.form["t"]).render()


@app.route("/saludo-bien")
def saludo_bien():
    # ok: plantilla-con-datos-del-usuario
    return render_template_string("<h1>Hola {{ n }}</h1>", n=request.args.get("nombre", ""))


@app.route("/saludo-bien2")
def saludo_bien2():
    # ok: plantilla-con-datos-del-usuario
    return render_template("saludo.html", nombre=request.args.get("nombre"))


PLANTILLAS = {"saludo": "<h1>Hola</h1>"}


@app.route("/lista")
def por_lista():
    # ok: plantilla-con-datos-del-usuario
    return render_template_string(PLANTILLAS.get(request.args.get("p"), "<p></p>"))
