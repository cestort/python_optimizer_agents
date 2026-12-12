import codecs
import io
import marshal
import os
import pathlib
import pty
import shutil
import sqlite3
import tarfile
import urllib.request
import xml.sax
import zipfile
from xml.dom import minidom, pulldom
from xml.etree import ElementTree

import aiofiles
import aiohttp
import dill
import flask
import httpx
import http.client
import jsonpickle
import jwt
import urllib3
import yaml
from django.db import models
from django.shortcuts import redirect as redirigir
from django.template import Template as PlantillaDjango
from django.utils.safestring import mark_safe
from fastapi import FastAPI
from jinja2 import Environment, Template
from jose import jwt as jose_jwt
from lxml import etree, objectify
from mako.template import Template as PlantillaMako
from markupsafe import Markup, escape
from sqlalchemy import text
from starlette.responses import FileResponse, HTMLResponse, RedirectResponse

api = FastAPI()
PLANTILLAS = {"saludo": "<h1>Hola</h1>"}
DESTINOS = {"inicio": "/", "perfil": "/perfil"}


@api.post("/m")
async def m(dato: str, otro: str):
    open(dato)  # salta: ruta-de-fichero-del-usuario (modulo builtins)
    io.open(dato)  # salta: ruta-de-fichero-del-usuario (modulo io)
    codecs.open(dato)  # salta: ruta-de-fichero-del-usuario (modulo codecs)
    await aiofiles.open(dato)  # salta: ruta-de-fichero-del-usuario (modulo aiofiles)
    os.remove(dato)  # salta: ruta-de-fichero-del-usuario (modulo os)
    shutil.copy(dato, "/tmp/copia")  # salta: ruta-de-fichero-del-usuario (modulo shutil)
    pathlib.Path(dato).read_bytes()  # salta: ruta-de-fichero-del-usuario (modulo pathlib)
    flask.send_file(dato)  # salta: ruta-de-fichero-del-usuario (modulo flask)
    FileResponse(dato)  # salta: ruta-de-fichero-del-usuario (modulo starlette)
    tarfile.open(dato)  # salta: ruta-de-fichero-del-usuario (modulo tarfile)
    zipfile.ZipFile(dato)  # salta: ruta-de-fichero-del-usuario (modulo zipfile)
    os.system("ls " + dato)  # salta: orden-de-shell (modulo os)
    pty.spawn(dato)  # salta: orden-de-shell (modulo pty)
    redirigir(dato)  # salta: redireccion-abierta (modulo django)
    flask.redirect(dato)  # salta: redireccion-abierta (modulo flask)
    RedirectResponse(dato)  # salta: redireccion-abierta (modulo starlette)
    httpx.get(dato)  # salta: ssrf-con-url-del-usuario (modulo httpx)
    urllib.request.urlopen(dato)  # salta: ssrf-con-url-del-usuario (modulo urllib.request)
    urllib3.PoolManager().request("GET", dato)  # salta: ssrf-con-url-del-usuario (modulo urllib3)
    http.client.HTTPConnection(dato)  # salta: ssrf-con-url-del-usuario (modulo http.client)
    async with aiohttp.ClientSession() as navegador:
        await navegador.get(dato)  # salta: ssrf-con-url-del-usuario (modulo aiohttp)
    sqlite3.connect("x.db").execute("SELECT * FROM t WHERE n = '" + dato + "'")  # salta: sql-con-datos-del-usuario (modulo sqlite3)
    text(f"SELECT * FROM t WHERE n = '{dato}'")  # salta: sql-con-datos-del-usuario (modulo sqlalchemy)
    models.Manager().raw("SELECT * FROM t WHERE n = '%s'" % dato)  # salta: sql-con-datos-del-usuario (modulo django)
    Template(dato)  # salta: plantilla-con-datos-del-usuario (modulo jinja2)
    Environment().from_string(dato)  # salta: plantilla-con-datos-del-usuario (modulo jinja2)
    PlantillaDjango(dato)  # salta: plantilla-con-datos-del-usuario (modulo django.template)
    PlantillaMako(dato)  # salta: plantilla-con-datos-del-usuario (modulo mako.template)
    marshal.loads(dato)  # salta: deserializacion-de-datos-del-usuario (modulo marshal)
    jsonpickle.decode(dato)  # salta: deserializacion-de-datos-del-usuario (modulo jsonpickle)
    dill.loads(dato)  # salta: deserializacion-de-datos-del-usuario (modulo dill)
    yaml.load(dato, Loader=yaml.Loader)  # salta: deserializacion-de-datos-del-usuario (modulo yaml)
    mark_safe(dato)  # salta: html-sin-escapar-con-datos-del-usuario (modulo django.utils.safestring)
    HTMLResponse(dato)  # salta: html-sin-escapar-con-datos-del-usuario (modulo starlette)
    etree.fromstring(dato)  # salta: xml-de-datos-del-usuario (modulo lxml.etree)
    objectify.fromstring(dato)  # salta: xml-de-datos-del-usuario (modulo lxml.objectify)
    minidom.parseString(dato)  # salta: xml-de-datos-del-usuario (modulo xml.dom.minidom)
    pulldom.parseString(dato)  # salta: xml-de-datos-del-usuario (modulo xml.dom.pulldom)
    xml.sax.parseString(dato, None)  # salta: xml-de-datos-del-usuario (modulo xml.sax)
    ElementTree.fromstring(dato)  # salta: xml-de-datos-del-usuario (modulo xml.etree.ElementTree)
    cabecera = jose_jwt.get_unverified_header(otro)
    jose_jwt.decode(otro, "k", algorithms=[cabecera["alg"]])  # salta: jwt-algoritmo-de-la-entrada (modulo jose.jwt)
    return None


@api.post("/contrastes")
async def contrastes(dato: str, otro: str):
    # contrastes: escapar antes de marcar como seguro, listas de permitidos
    mark_safe(escape(dato) + "<br>")
    Markup(Markup.escape(dato))
    if dato in PLANTILLAS:
        Template(dato)
    Template(PLANTILLAS.get(otro, "<p></p>"))
    redirigir(DESTINOS.get(otro, "/"))
    return None
