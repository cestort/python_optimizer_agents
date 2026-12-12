from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from markupsafe import Markup

api = FastAPI()


def vista(request):
    # ruleid: html-sin-escapar-con-datos-del-usuario
    return mark_safe("<b>" + request.GET.get("t", "") + "</b>")


@api.get("/eco")
def eco(texto: str):
    # ruleid: html-sin-escapar-con-datos-del-usuario
    return HTMLResponse(f"<p>{texto}</p>")


def vista_bien(request):
    # ok: html-sin-escapar-con-datos-del-usuario
    return mark_safe("<b>" + escape(request.GET.get("t", "")) + "</b>")


def fijo():
    # ok: html-sin-escapar-con-datos-del-usuario
    return Markup("<b>fijo</b>")


def vista_bien2(request):
    # ok: html-sin-escapar-con-datos-del-usuario
    return mark_safe(format_html("<b>{}</b>", request.GET.get("t", "")))


@api.get("/eco-bien")
def eco_bien(texto: str):
    # ok: html-sin-escapar-con-datos-del-usuario
    return Markup(Markup.escape(texto))
