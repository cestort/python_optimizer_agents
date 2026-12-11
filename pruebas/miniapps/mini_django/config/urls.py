from django.urls import path

from tienda import views

urlpatterns = [
    path("salud", views.salud),
    path("precio", views.precio),
    path("edad/<int:edad>", views.edad),
    path("pedidos", views.pedidos),
    path("sorteo", views.sorteo),
    path("pagina", views.pagina),
]
