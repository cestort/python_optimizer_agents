from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from fastapi.responses import RedirectResponse
from flask import url_for


def vista1(request):
    # ruleid: redireccion-abierta
    return redirect(request.GET.get("next", "/"))


def vista2(request):
    siguiente = request.POST.get("next")
    # ruleid: redireccion-abierta
    return HttpResponseRedirect(siguiente)


@app.route("/salir")
def salir():
    destino = request.args.get("volver")
    # ruleid: redireccion-abierta
    return redirect(destino)


@api.get("/ir")
def ir(next: str):
    # ruleid: redireccion-abierta
    return RedirectResponse(url=next)


def vista_bien(request):
    siguiente = request.GET.get("next", "/")
    if not url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}):
        siguiente = "/"
    # ok: redireccion-abierta
    return redirect(siguiente)


@app.route("/bien")
def bien():
    destino = request.args.get("volver", "")
    if not destino.startswith("/") or destino.startswith("//"):
        destino = url_for("inicio")
    # ok: redireccion-abierta
    return redirect(destino)


def fijo(request):
    # ok: redireccion-abierta
    return redirect("/inicio")


@app.route("/nombre")
def por_nombre():
    # ok: redireccion-abierta
    return redirect(url_for("perfil", usuario=request.args.get("u")))
