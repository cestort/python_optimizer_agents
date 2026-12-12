import asyncio
import os
import shlex
import subprocess

from flask import Flask, request

app = Flask(__name__)


@app.route("/ping")
def ping():
    host = request.args["h"]
    # ruleid: orden-de-shell
    return os.popen("ping -c 1 " + host).read()


@app.route("/ping2")
def ping2():
    destino = request.form.get("d")
    # ruleid: orden-de-shell
    return subprocess.check_output(f"nslookup {destino}", shell=True)


@app.route("/comprimir")
async def comprimir():
    # ruleid: orden-de-shell
    await asyncio.create_subprocess_shell("tar czf copia.tgz " + request.args["dir"])


@app.route("/ping-bien")
def ping_bien():
    # ok: orden-de-shell
    return subprocess.check_output(["ping", "-c", "1", request.args["h"]])


@app.route("/ping-bien2")
def ping_bien2():
    # ok: orden-de-shell
    return os.popen("ping -c 1 " + shlex.quote(request.args["h"])).read()


def limpiar():
    # ok: orden-de-shell
    os.system("rm -rf /tmp/cache-fija")
