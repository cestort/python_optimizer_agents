"""Vistas de la mini aplicación Django: JSON y una página HTML con formulario (token CSRF)."""
import json
import uuid
from decimal import Decimal

from django.http import HttpResponseBadRequest, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import azar, calculos
from .models import Pedido


def salud(request):
    return JsonResponse({"ok": True, "hora": azar.sello()})


def precio(request):
    try:
        valor = calculos.precio_final(float(request.GET["precio"]), int(request.GET.get("descuento", 0)))
    except (KeyError, ValueError) as exc:
        return HttpResponseBadRequest(str(exc))
    return JsonResponse({"precio_final": valor})


def edad(request, edad):
    return JsonResponse({"categoria": calculos.categoria_edad(edad)})


@require_http_methods(["GET", "POST"])
def pedidos(request):
    if request.method == "POST":
        datos = json.loads(request.body)
        total = calculos.precio_final(float(datos["importe"]), int(datos.get("descuento", 0)))
        pedido = Pedido.objects.create(
            codigo=str(uuid.uuid4()), creado=timezone.now(), cliente=datos["cliente"], total=Decimal(str(total))
        )
        return JsonResponse(
            {"codigo": pedido.codigo, "creado": pedido.creado.isoformat(), "total": float(pedido.total)}, status=201
        )
    lista = [
        {"codigo": p.codigo, "creado": p.creado.isoformat(), "cliente": p.cliente, "total": float(p.total)}
        for p in Pedido.objects.all()
    ]
    return JsonResponse({"pedidos": lista})


def sorteo(request):
    return JsonResponse({"numeros": azar.sorteo(int(request.GET.get("n", 5)))})


def pagina(request):
    get_token(request)
    return render(request, "tienda/pagina.html", {"sello": azar.sello(), "referencia": azar.nuevo_id(),
                                                   "pedidos": Pedido.objects.count()})
