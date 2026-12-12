from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from flask import Flask, jsonify, make_response, request
from lxml import etree

app = Flask(__name__)
sub = FastAPI(debug=True)  # salta: depuracion-encendida
app.debug = True  # salta: depuracion-encendida
app.config["DEBUG"] = True  # salta: depuracion-encendida
otra = FastAPI(debug=False)
PERMITIDOS = {"https://app.ejemplo.invalid"}


@app.after_request
def cors(respuesta):
    origen = request.headers.get("Origin")
    respuesta.headers["Access-Control-Allow-Origin"] = origen  # salta: cors-refleja-origen
    respuesta.headers["Access-Control-Allow-Credentials"] = "true"
    return respuesta


def cabeceras_cors(peticion, respuesta):
    respuesta.headers.set("Access-Control-Allow-Origin", peticion.META["HTTP_ORIGIN"])  # salta: cors-refleja-origen
    respuesta.headers.set("Access-Control-Allow-Credentials", "true")


@app.after_request
def cors_bien(respuesta):
    origen = request.headers.get("Origin")
    if origen in PERMITIDOS:
        respuesta.headers["Access-Control-Allow-Origin"] = origen
        respuesta.headers["Access-Control-Allow-Credentials"] = "true"
    return respuesta


def cors_sin_credenciales(respuesta):
    respuesta.headers["Access-Control-Allow-Origin"] = request.headers.get("Origin")
    return respuesta


def leer_xml(datos):
    parser = etree.XMLParser(load_dtd=True, resolve_entities=True)  # salta: xml-entidades-externas
    return etree.fromstring(datos, parser)


def leer_xml_red(datos):
    return etree.fromstring(datos, etree.XMLParser(no_network=False))  # salta: xml-entidades-externas


def leer_xml_bien(datos):
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    return etree.fromstring(datos, parser)


@app.route("/entrar")
def entrar():
    r = make_response("hola")
    r.set_cookie("sesion", "valor")  # salta: cookie-sin-httponly
    r.set_cookie(key="token_acceso", value="v", secure=True)  # salta: cookie-sin-httponly
    r.set_cookie(nombre_cookie, "v")  # salta: cookie-sin-httponly
    r.set_cookie("sessionid", "v", httponly=False)  # salta: cookie-sin-httponly
    r.set_cookie("sesion2", "v", httponly=True, secure=True, samesite="Lax")
    r.set_cookie("tema", "oscuro")
    r.set_cookie("sesion3", "v", httponly=True, samesite="None")  # salta: cookie-samesite-none-sin-secure
    r.set_cookie("sesion4", "v", httponly=True, secure=True, samesite="None")
    return r


@app.errorhandler(Exception)
def error(e):
    return jsonify(error=str(e)), 500  # salta: detalle-del-error-en-respuesta


@app.errorhandler(404)
def no_encontrado(e):
    return jsonify(error="no existe"), 404


@sub.exception_handler(Exception)
async def manejador(request, exc):
    return JSONResponse({"detail": repr(exc)}, status_code=500)  # salta: detalle-del-error-en-respuesta


def manejador_registrado(request, exc):
    return JSONResponse({"detail": exc.args}, status_code=500)  # salta: detalle-del-error-en-respuesta


otra.add_exception_handler(Exception, manejador_registrado)


@app.route("/x")
def x():
    try:
        return hacer()
    except Exception as fallo:
        return {"detalle": f"{fallo}"}, 500  # salta: detalle-del-error-en-respuesta


@sub.get("/z")
async def z():
    try:
        return hacer()
    except Exception as exc:
        raise HTTPException(status_code=500, detail="fallo: %s" % exc)  # salta: detalle-del-error-en-respuesta


@app.route("/y")
def y():
    try:
        return hacer()
    except ValueError as fallo:
        return {"error": str(fallo)}, 400  # salta: detalle-del-error-en-respuesta


@app.route("/w")
def w():
    try:
        return hacer()
    except Exception:
        app.logger.exception("fallo")
        return {"error": "interno"}, 500


@app.route("/bd")
def bd():
    try:
        return hacer()
    except sqlite3.Error as fallo:
        return {"error": fallo.args[0]}, 500  # salta: detalle-del-error-en-respuesta
