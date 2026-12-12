import httpx
import requests
from flask import Flask, request
from urllib.parse import urlparse

app = Flask(__name__)
PERMITIDOS = {"api.ejemplo.invalid"}


@app.route("/traer")
def traer():
    # ruleid: ssrf-con-url-del-usuario
    return requests.get(request.args["url"], timeout=5).text


@app.route("/traer2")
async def traer2():
    destino = request.args.get("destino")
    async with httpx.AsyncClient() as client:
        # ruleid: ssrf-con-url-del-usuario
        return (await client.get(destino)).text


@app.route("/traer-bien")
def traer_bien():
    url = request.args["url"]
    if urlparse(url).hostname not in PERMITIDOS:
        return "no"
    # ok: ssrf-con-url-del-usuario
    return requests.get(url, timeout=5).text


def fijo():
    # ok: ssrf-con-url-del-usuario
    return requests.get("https://api.ejemplo.invalid/estado", timeout=5)
