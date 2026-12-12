import ast

from flask import Flask, request

app = Flask(__name__)


@app.route("/calc")
def calc():
    # ruleid: eval-con-datos-del-usuario
    return str(eval(request.args["expr"]))


@app.route("/ejecutar", methods=["POST"])
def ejecutar():
    codigo = request.get_json()["codigo"]
    # ruleid: eval-con-datos-del-usuario
    exec(codigo)


@app.route("/calc-bien")
def calc_bien():
    # ok: eval-con-datos-del-usuario
    return str(eval(str(ast.literal_eval(request.args["expr"]))))


def fijo():
    # ok: eval-con-datos-del-usuario
    return eval("1 + 1")
