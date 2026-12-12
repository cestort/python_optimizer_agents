import xml.sax
from xml.dom import minidom

import defusedxml.ElementTree as SeguroET
from flask import Flask, request
from lxml import etree, objectify

app = Flask(__name__)


@app.route("/xml", methods=["POST"])
def xml():
    # ruleid: xml-de-datos-del-usuario
    return etree.fromstring(request.data)


@app.route("/xml2", methods=["POST"])
def xml2():
    datos = request.get_data()
    # ruleid: xml-de-datos-del-usuario
    return objectify.fromstring(datos)


@app.route("/xml3", methods=["POST"])
def xml3():
    # ruleid: xml-de-datos-del-usuario
    return minidom.parseString(request.data)


@app.route("/xml-bien", methods=["POST"])
def xml_bien():
    # ok: xml-de-datos-del-usuario
    return SeguroET.fromstring(request.data)


def local():
    # ok: xml-de-datos-del-usuario
    return etree.fromstring(b"<a/>")
