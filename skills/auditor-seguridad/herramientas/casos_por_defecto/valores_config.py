import hashlib
import os
import ssl

import aiohttp
import httpx
import jwt
import requests
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from flask import Flask
from jose import jwt as jose_jwt
from lxml import etree
from rest_framework.authentication import SessionAuthentication

from opciones_comunes import CORS_ABIERTO, CORS_CERRADO, OPCIONES_HTTP, OPCIONES_HTTP_BIEN

AJUSTES_APP = {"debug": True, "title": "panel"}
OPCIONES_COOKIE = {"httponly": False, "secure": True}
OPCIONES_COOKIE_BIEN = {"httponly": True, "secure": True, "samesite": "Lax"}
ARRANQUE = {"host": "127.0.0.1", "forwarded_allow_ips": "*"}
ITERACIONES = 1000
ALGORITMOS = ["HS256", "none"]
ALGORITMOS_MEZCLADOS = ["HS256", "RS256"]
OPCIONES_JWT = {"verify_signature": False}
OPCIONES_XML = {"resolve_entities": True}
VERIFICAR_TLS = os.getenv("VERIFICAR_TLS", "false").lower() == "true"  # salta: falla-abierto
JWT_SECRETO = getattr(object(), "JWT_SECRETO", __name__)  # salta: secreto-de-reserva (valor predecible)


def traer(url):
    return requests.get(url, **OPCIONES_HTTP)  # salta: tls-sin-verificar (dict importado de otro módulo)


def traer_bien(url):
    return requests.get(url, **OPCIONES_HTTP_BIEN)


def traer_con_sesion(url):
    sesion = requests.Session()
    sesion.verify = False  # salta: tls-sin-verificar (asignación al atributo)
    return sesion.get(url)


def descargar(url, verificar=False):
    return requests.get(url, verify=verificar)  # salta: tls-sin-verificar (valor por defecto del parámetro)


def cliente():
    return httpx.Client(verify=VERIFICAR_TLS)  # salta: tls-sin-verificar (reserva de una variable de entorno)


def cliente_bien():
    return httpx.Client(verify=os.getenv("CA_BUNDLE"))


def conector():
    return aiohttp.TCPConnector(ssl=False)  # salta: tls-sin-verificar


def contexto():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False  # salta: tls-sin-verificar
    ctx.verify_mode = ssl.CERT_NONE  # salta: tls-sin-verificar
    return ctx


app = FastAPI(**AJUSTES_APP)  # salta: depuracion-encendida (dict desempaquetado)
app.add_middleware(CORSMiddleware, **CORS_ABIERTO)  # salta: cors-comodin-con-credenciales (dict importado)
app.add_middleware(CORSMiddleware, **CORS_CERRADO)


def crear_app(depurar=True):
    return FastAPI(debug=depurar)  # salta: depuracion-encendida (valor por defecto del parámetro)


def crear_app_bien(depurar=False):
    return FastAPI(debug=depurar)


def arrancar():
    uvicorn.run(app, **ARRANQUE)  # salta: proxy-confia-en-cualquiera


def cookies(respuesta, valor):
    respuesta.set_cookie("sesion", valor, 3600, None, "/", None, True, False)  # salta: cookie-sin-httponly (posicional)
    respuesta.set_cookie("token", valor, **OPCIONES_COOKIE)  # salta: cookie-sin-httponly (**opciones)
    respuesta.set_cookie("token2", valor, **OPCIONES_COOKIE_BIEN)
    respuesta.set_cookie("sesion3", valor, 3600, None, "/", None, True, True, "Lax")


def guardar(password, sal):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), sal, ITERACIONES)  # salta: contrasena-con-hash-debil


def leer_token(token, clave):
    return jwt.decode(token, clave, algorithms=ALGORITMOS)  # salta: jwt-algoritmo-none


def leer_token2(token, clave):
    return jwt.decode(token, clave, algorithms=ALGORITMOS_MEZCLADOS)  # salta: jwt-algoritmos-mezclados


def leer_token3(token, clave):
    return jwt.decode(token, clave, algorithms=["HS256"], options=OPCIONES_JWT)  # salta: jwt-sin-verificar


def leer_token4(token, clave):
    return jose_jwt.decode(token, clave, algorithms=["RS256", "HS256"])  # salta: jwt-algoritmos-mezclados (modulo jose.jwt)


def leer_token_bien(token, clave):
    return jwt.decode(token, clave, algorithms=["HS256"])


def analizador():
    return etree.XMLParser(**OPCIONES_XML)  # salta: xml-entidades-externas


class SinCsrf(SessionAuthentication):
    def enforce_csrf(self, request):  # salta: csrf-desactivado
        return


class ConCsrf(SessionAuthentication):
    def enforce_csrf(self, request):
        return super().enforce_csrf(request)


flask_app = Flask(__name__)
flask_app.config.update(WTF_CSRF_ENABLED=False)  # salta: csrf-desactivado


class ConfigBase:
    DEBUG = False
    SECRET_KEY = os.environ.get("SECRET_KEY") or "clave-por-defecto-de-la-base"  # salta: secreto-de-reserva


class ProductionConfig(ConfigBase):
    DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"  # salta: depuracion-por-defecto (clase usada por from_object)


class DevelopmentConfig(ConfigBase):
    DEBUG = True


flask_app.config.from_object(os.environ.get("APP_CONFIG", "valores_config.ProductionConfig"))
