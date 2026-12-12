import jwt
from flask import request


def verificar(token, clave):
    cabecera = jwt.get_unverified_header(token)
    # ruleid: jwt-algoritmo-de-la-entrada
    return jwt.decode(token, clave, algorithms=[cabecera["alg"]])


def verificar2(clave):
    # ruleid: jwt-algoritmo-de-la-entrada
    return jwt.decode(request.headers["Authorization"], clave, algorithms=[request.args["alg"]])


def verificar_bien(token, clave):
    # ok: jwt-algoritmo-de-la-entrada
    return jwt.decode(token, clave, algorithms=["HS256"])
