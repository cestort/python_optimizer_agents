import pickle

import yaml
from flask import Flask, request

app = Flask(__name__)


@app.route("/cargar", methods=["POST"])
def cargar():
    # ruleid: deserializacion-de-datos-del-usuario
    return str(pickle.loads(request.data))


@app.route("/cargar-yaml", methods=["POST"])
def cargar_yaml():
    texto = request.get_data()
    # ruleid: deserializacion-de-datos-del-usuario
    return str(yaml.load(texto, Loader=yaml.Loader))


@app.route("/cargar-yaml-bien", methods=["POST"])
def cargar_yaml_bien():
    # ok: deserializacion-de-datos-del-usuario
    return str(yaml.load(request.data, Loader=yaml.SafeLoader))


def local():
    with open("cache.pkl", "rb") as fh:
        # ok: deserializacion-de-datos-del-usuario
        return pickle.load(fh)
